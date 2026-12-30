#!/usr/bin/env node
// -*- coding: utf-8 -*-
/**
 * Background CDP Bridge for Doubao Work desktop client (`127.0.0.1:19841`).
 *
 * Submits a prompt to a fresh Doubao Work task tab in the background (no OS window
 * activation or mouse/keyboard hijacking), selects the requested model & effort
 * (e.g. "Qwen 4 Max" / "高"), waits for generation to finish, and prints JSON:
 *   {"ok": true, "model": "...", "text": "...", "thinking_len": 123, "elapsed_ms": 4567}
 *
 * Strictly zero fallback: on any error, prints {"ok": false, "error": "..."} and exits non-zero.
 */
import { chromium } from 'playwright-core';
import { readFile } from 'node:fs/promises';
import { parseArgs } from 'node:util';

const EDITOR_SELECTOR = [
  'textarea[data-testid="chat_input_input"]',
  '[data-testid="chat_input_input"] textarea',
  '[data-testid="chat_input_input"][contenteditable="true"]',
  '[data-testid="chat_input_input"] [contenteditable="true"]',
].join(', ');

function isOwnFrame(frame) {
  try {
    const { protocol, hostname } = new URL(frame.url());
    return (
      (protocol === 'chrome:' && hostname === 'doubaowork-chat') ||
      (protocol === 'doubaowork:' && ['doubaowork-chat', 'doubaoworkapp', 'doubao-office'].includes(hostname)) ||
      (protocol === 'https:' && ['www.doubao.com', 'doubao.com'].includes(hostname))
    );
  } catch {
    return false;
  }
}

const visible = loc => loc.filter({ visible: true });
const tid = (frame, id) => visible(frame.getByTestId(id));

async function pressControl(locator, label = 'control') {
  await locator.evaluate((el, lbl) => {
    if (!el.checkVisibility() || el.closest(':disabled,[aria-disabled="true"]')) {
      throw new Error(`Desktop control [${lbl}] is hidden or disabled.`);
    }
    const mouse = { bubbles: true, cancelable: true, composed: true, button: 0 };
    const pointer = { ...mouse, pointerType: 'mouse', pointerId: 1, isPrimary: true };
    el.dispatchEvent(new PointerEvent('pointerdown', { ...pointer, buttons: 1 }));
    el.dispatchEvent(new MouseEvent('mousedown', { ...mouse, buttons: 1 }));
    el.dispatchEvent(new PointerEvent('pointerup', pointer));
    el.dispatchEvent(new MouseEvent('mouseup', mouse));
    if (el.isConnected) el.click();
  }, label);
}

async function dismiss(frame) {
  await frame.evaluate(() => {
    const target = document.activeElement || document.body;
    for (const type of ['keydown', 'keyup']) {
      target.dispatchEvent(new KeyboardEvent(type, { key: 'Escape', code: 'Escape', bubbles: true, cancelable: true }));
    }
  });
}

async function enterText(editor, value) {
  await editor.evaluate((el, text) => {
    if (!el.checkVisibility()) throw new Error('Task editor is hidden.');
    el.focus({ preventScroll: true });
    if (document.activeElement !== el) throw new Error('Could not select the task editor in the renderer.');
    if (el instanceof HTMLTextAreaElement) {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(el, text);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return;
    }
    const transfer = new DataTransfer();
    transfer.setData('text/plain', text);
    const paste = new ClipboardEvent('paste', { clipboardData: transfer, bubbles: true, cancelable: true });
    const before = el.textContent;
    if (el.dispatchEvent(paste) && el.textContent === before) {
      if (!document.execCommand('insertText', false, text)) {
        throw new Error('Editor declined background text insertion.');
      }
    }
  }, value);
}

async function whileBackground(page, action) {
  const session = await page.context().newCDPSession(page);
  try {
    await session.send('Emulation.setFocusEmulationEnabled', { enabled: true });
    return await action();
  } finally {
    try {
      await session.send('Emulation.setFocusEmulationEnabled', { enabled: false });
    } finally {
      await session.detach();
    }
  }
}

async function findSurface(frames, makeLocator, timeoutMs = 10000) {
  const deadline = Date.now() + timeoutMs;
  do {
    const found = [];
    for (const frame of frames().filter(isOwnFrame)) {
      const locator = makeLocator(frame);
      const count = await locator.count();
      if (count > 1) throw new Error('Multiple matching controls in the desktop app.');
      if (count === 1) found.push({ frame, locator });
    }
    if (found.length > 1) throw new Error('Multiple matching desktop task views.');
    if (found.length === 1) return found[0];
    await new Promise(resolve => setTimeout(resolve, 150));
  } while (Date.now() < deadline);
  throw new Error('Expected desktop task control was unavailable.');
}

async function selectSetting(frame, value, isEffort) {
  const trigger = tid(frame, 'chat_input_action_model');
  if ((await trigger.count()) !== 1) throw new Error('Expected one model selector.');
  if ((await trigger.innerText()).split('\n').map(v => v.trim()).includes(value)) return;
  await pressControl(trigger, 'chat_input_action_model');
  const menu = visible(frame.getByRole('menu'));
  await menu.first().waitFor({ state: 'visible', timeout: 5000 });
  if (isEffort) {
    await menu.getByRole('menuitem', { name: /^推理强度/ }).hover();
    await new Promise(resolve => setTimeout(resolve, 250));
  }
  const option = isEffort
    ? visible(frame.getByRole('menuitem', { name: value, exact: true }))
    : visible(menu.getByTitle(value, { exact: true }));
  await option.first().waitFor({ state: 'visible', timeout: 5000 });
  await pressControl(option.first(), `setting:${value}`);
  for (let i = 0; i < 2 && (await menu.count()); i++) await dismiss(frame);
  await new Promise(resolve => setTimeout(resolve, 150));
  if (!(await trigger.innerText()).split('\n').map(v => v.trim()).includes(value)) {
    throw new Error(`Model selector did not confirm requested setting: ${value}`);
  }
}

async function sampleReplyState(frame) {
  return frame.evaluate(() => {
    const visIds = [];
    for (const el of document.querySelectorAll('[data-testid]')) {
      if (el.getClientRects().length) {
        visIds.push(el.getAttribute('data-testid'));
      }
    }
    const receives = Array.from(document.querySelectorAll('[data-testid="receive_message"]')).map(r => {
      // Collect ONLY final reply text (exclude thinking blocks!)
      const textEls = Array.from(r.querySelectorAll('[data-testid="message_text_content"]')).filter(
        x => !x.closest('[data-testid="message_thinking"]')
      );
      const texts = textEls.map(x => (x.innerText || '').trim()).filter(Boolean);
      const thinkEls = Array.from(r.querySelectorAll('[data-testid="message_thinking"]'));
      const thinkLen = thinkEls.map(x => (x.innerText || '').trim()).join('').length;
      const childTids = [...new Set(
        Array.from(r.querySelectorAll('[data-testid]'))
          .filter(x => x.getClientRects().length)
          .map(x => x.getAttribute('data-testid'))
      )];
      return { text: texts.join('\n\n').trim(), thinkLen, childTids };
    });
    const stopIds = visIds.filter(id => /(?:stop_btn|stop_button|stop_generating|abort_button|cancel_generating)/i.test(id));
    const errorTexts = Array.from(document.querySelectorAll('[role="alert"], .semi-toast-content'))
      .filter(el => el.getClientRects().length)
      .map(el => (el.innerText || '').trim())
      .filter(Boolean);
    return {
      receives,
      stopIds: [...new Set(stopIds)],
      hasSendBtn: visIds.includes('chat_input_send_button'),
      errorTexts,
      allVisIds: [...new Set(visIds)],
    };
  });
}

async function runBridge() {
  const { values } = parseArgs({
    args: process.argv.slice(2),
    options: {
      port: { type: 'string', default: '19841' },
      model: { type: 'string', default: 'Qwen 4 Max' },
      effort: { type: 'string', default: '高' },
      'prompt-file': { type: 'string' },
      prompt: { type: 'string' },
      'timeout-ms': { type: 'string', default: '240000' },
      debug: { type: 'boolean', default: false },
    },
  });

  const port = Number(values.port || 19841);
  const timeoutMs = Math.max(15000, Number(values['timeout-ms'] || 240000));
  const promptText = values['prompt-file']
    ? (await readFile(values['prompt-file'], 'utf8')).replace(/^\uFEFF/, '').trim()
    : String(values.prompt || '').trim();
  if (!promptText) {
    throw new Error('Missing --prompt or --prompt-file');
  }

  const root = `http://127.0.0.1:${port}`;
  const t0 = Date.now();
  const browser = await chromium.connectOverCDP(root, { timeout: 8000, noDefaults: true });
  try {
    for (const ctx of browser.contexts()) ctx.setDefaultTimeout(8000);
    const frames = () => browser.contexts().flatMap(ctx => ctx.pages().flatMap(page => page.frames()));
    const mainPages = frames().filter(f => !f.parentFrame() && f.url().startsWith('chrome://doubaowork-chat/'));
    if (mainPages.length !== 1) {
      throw new Error(`Expected one Doubao Work task window (found ${mainPages.length}).`);
    }

    return await whileBackground(mainPages[0].page(), async () => {
      // Check if an already-fresh blank composer is open, otherwise click create_office_task_button!
      let frame = null;
      let editor = null;
      for (const f of frames().filter(isOwnFrame)) {
        const ed = visible(f.locator(EDITOR_SELECTOR));
        if ((await ed.count()) === 1) {
          const msgCount = await tid(f, 'message_text_content').count();
          const draftTxt = await ed.evaluate(el => (el.value ?? el.innerText).trim());
          if (msgCount === 0 && !draftTxt) {
            frame = f;
            editor = ed;
            break;
          }
        }
      }
      if (!frame) {
        // Prefer enabled create_office_task_button, fall back to enabled create_conversation_button!
        let clickedNew = false;
        const pageSetBefore = new Set(frames().map(f => f.page()));
        let activePage = mainPages[0].page();
        for (const btnId of ['create_office_task_button', 'create_conversation_button']) {
          for (const f of frames().filter(isOwnFrame)) {
            const loc = tid(f, btnId);
            if ((await loc.count()) === 1) {
              const isEnabled = await loc.evaluate(
                el => el.checkVisibility() && !el.closest(':disabled,[aria-disabled="true"]')
              );
              if (isEnabled) {
                activePage = f.page();
                await pressControl(loc, btnId);
                clickedNew = true;
                break;
              }
            }
          }
          if (clickedNew) break;
        }
        if (!clickedNew) {
          throw new Error('Neither create_office_task_button nor create_conversation_button is enabled.');
        }
        const taskFrames = () => frames().filter(f => f.page() === activePage || !pageSetBefore.has(f.page()));
        const found = await findSurface(taskFrames, f => visible(f.locator(EDITOR_SELECTOR)));
        frame = found.frame;
        editor = found.locator;
      }

      // Ensure fresh blank composer
      const messages = tid(frame, 'message_text_content');
      await messages.first().waitFor({ state: 'hidden', timeout: 6000 }).catch(() => {});
      const preSendCount = await tid(frame, 'send_message').count();
      const preReceiveCount = await tid(frame, 'receive_message').count();
      if (await editor.evaluate(el => (el.value ?? el.innerText).trim())) {
        throw new Error('Task composer is not empty; aborting to avoid clobbering user draft.');
      }

      const collapse = visible(frame.getByRole('button', { name: '收起标签页', exact: true }));
      if ((await collapse.count()) === 1) await pressControl(collapse, 'collapse_side_pane');

      if (values.model) await selectSetting(frame, values.model, false);
      if (values.effort) await selectSetting(frame, values.effort, true);
      const selectedLabel = (await tid(frame, 'chat_input_action_model').innerText()).trim().replace(/\s+/g, ' ');

      await enterText(editor, promptText);
      const draft = await editor.evaluate(el => el.value ?? el.innerText);
      const norm = s => String(s || '').replace(/\s+/g, ' ').trim();
      if (norm(draft) !== norm(promptText)) {
        throw new Error('Entered task text did not match prompt.');
      }

      const send = tid(frame, 'chat_input_send_button');
      await send.waitFor({ state: 'visible', timeout: 5000 });
      if (!(await send.isEnabled())) {
        throw new Error('Send button is disabled.');
      }
      await pressControl(send, 'chat_input_send_button');

      // Confirm user prompt appeared in conversation (immune to Markdown formatting)
      const sendDeadline = Date.now() + 20000;
      let sentConfirmed = false;
      while (Date.now() < sendDeadline) {
        const curSendCount = await tid(frame, 'send_message').count();
        const curMsgCount = await messages.count();
        if (curSendCount > preSendCount || (preSendCount === 0 && curMsgCount > 0)) {
          sentConfirmed = true;
          break;
        }
        await new Promise(resolve => setTimeout(resolve, 200));
      }
      if (!sentConfirmed) {
        throw new Error('Submitted prompt did not appear in Doubao Work conversation within 20s.');
      }

      // Wait for generation start & completion
      const deadline = t0 + timeoutMs;
      let lastText = '';
      let lastThinkLen = 0;
      let stableTextTicks = 0;
      let sawReceive = false;
      const debugLog = [];

      while (Date.now() < deadline) {
        await new Promise(resolve => setTimeout(resolve, 1200));
        const snap = await sampleReplyState(frame);
        const latestRec = snap.receives.length > preReceiveCount ? snap.receives[snap.receives.length - 1] : null;
        const curText = latestRec ? latestRec.text : '';
        const curThink = latestRec ? latestRec.thinkLen : 0;
        // Completion actions MUST belong to the assistant's own `receive_message` (not the user's send_message!)
        const recDoneActions = latestRec
          ? latestRec.childTids.filter(id =>
              ['message_action_copy', 'message_action_regenerate', 'message_action_like', 'audio_play_button'].includes(id)
            )
          : [];
        if (latestRec && (curText || curThink > 0)) sawReceive = true;

        if (values.debug) {
          debugLog.push({
            t: Date.now() - t0,
            textLen: curText.length,
            thinkLen: curThink,
            stopIds: snap.stopIds,
            recDoneActions,
            hasSendBtn: snap.hasSendBtn,
            errors: snap.errorTexts,
          });
        }

        // Check for hard quota/error toast if nothing generated
        if (!curText && snap.errorTexts.some(e => /额度|上限|失败|错误|limit|quota|error|网络异常/i.test(e))) {
          throw new Error(`Doubao Work UI error: ${snap.errorTexts.join(' | ')}`);
        }

        const isGenerating = snap.stopIds.length > 0;
        if (curText && !isGenerating && curText === lastText && curThink === lastThinkLen) {
          stableTextTicks += 1;
          const hasDoneAction = recDoneActions.length > 0;
          if ((hasDoneAction && stableTextTicks >= 2) || stableTextTicks >= 8) {
            const out = {
              ok: true,
              model: selectedLabel,
              text: curText,
              thinking_len: curThink,
              elapsed_ms: Date.now() - t0,
            };
            if (values.debug) {
              out.debug_log = debugLog;
              out.final_vis_ids = snap.allVisIds;
            }
            return out;
          }
        } else {
          stableTextTicks = 0;
          lastText = curText;
          lastThinkLen = curThink;
        }
      }

      throw new Error(
        `Doubao Work reply timed out after ${timeoutMs}ms (sawReceive=${sawReceive}, lastTextLen=${lastText.length}, lastThinkLen=${lastThinkLen})`
      );
    });
  } finally {
    await browser.close();
  }
}

try {
  const result = await runBridge();
  console.log(JSON.stringify(result));
} catch (err) {
  console.error(JSON.stringify({ ok: false, error: String(err?.message || err) }));
  process.exitCode = 1;
}
