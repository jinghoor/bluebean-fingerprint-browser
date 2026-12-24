// BlueBean's native TikTok link command. Never accept code, a media URL, or
// a local file path from the renderer. Only a validated post path is passed
// into the browser's isolated world in the original document.
#ifndef CHROME_BROWSER_RENDERER_CONTEXT_MENU_BLUEBEAN_TIKTOK_DOWNLOAD_H_
#define CHROME_BROWSER_RENDERER_CONTEXT_MENU_BLUEBEAN_TIKTOK_DOWNLOAD_H_

#include <optional>
#include <string>
#include <string_view>

#include "base/json/string_escape.h"
#include "base/strings/strcat.h"
#include "base/strings/string_util.h"
#include "base/strings/utf_string_conversions.h"
#include "chrome/common/chrome_isolated_world_ids.h"
#include "content/public/browser/context_menu_params.h"
#include "content/public/browser/render_frame_host.h"
#include "url/gurl.h"

namespace bluebean {

inline bool IsTikTokWebUrl(const GURL& url) {
  return url.is_valid() && url.SchemeIs("https") && !url.has_port() &&
         !url.has_username() && !url.has_password() &&
         (url.host() == "www.tiktok.com" || url.host() == "tiktok.com" ||
          url.host() == "m.tiktok.com");
}

// This check runs in the browser process both on menu creation and execution.
// Do not trust the renderer's claim that the link belongs to a video card.
inline std::optional<std::string> TikTokVideoPath(
    content::RenderFrameHost* frame,
    const content::ContextMenuParams& params) {
  const GURL& link = params.link_url;
  if (!IsTikTokWebUrl(link) || !frame || !frame->IsInPrimaryMainFrame() ||
      !frame->IsRenderFrameLive() ||
      !IsTikTokWebUrl(frame->GetLastCommittedURL()) ||
      frame->GetLastCommittedURL() != params.page_url ||
      frame->GetLastCommittedOrigin().opaque()) {
    return std::nullopt;
  }

  std::string_view path = link.path();
  if (path.ends_with('/')) {
    path.remove_suffix(1);
  }
  std::string_view author;
  if (path.starts_with("/@")) {
    const size_t slash = path.find('/', 2);
    if (slash == std::string_view::npos || slash > 66) {
      return std::nullopt;
    }
    author = path.substr(2, slash - 2);
    for (char c : author) {
      if (!base::IsAsciiAlphaNumeric(c) && c != '_' && c != '.') {
        return std::nullopt;
      }
    }
    path.remove_prefix(slash);
  } else if (path.starts_with("/share/video/")) {
    path.remove_prefix(6);
  }
  if (!path.starts_with("/video/")) {
    return std::nullopt;
  }
  const std::string_view id = path.substr(7);
  if (id.size() < 15 || id.size() > 20 || id.front() == '0' ||
      !base::ContainsOnlyChars(id, "0123456789")) {
    return std::nullopt;
  }
  // TikTok's ID-only share links resolve to /@/video/<id>/.
  return base::StrCat({"/@", author, "/video/", id, "/"});
}

// Only invoked on explicit selection. The page cannot replace our fetch,
// parsing or download functions. The renderer owns the transfer and drops it
// on navigation. Chromium handles the final filename, policy and save UI.
inline constexpr char kTikTokDownloadScript[] = R"BBJS(
(async path => {
  'use strict';
  if (self !== top || !['https://www.tiktok.com', 'https://tiktok.com',
                         'https://m.tiktok.com'].includes(location.origin)) return;
  const post = /^\/@([a-zA-Z0-9_.]{0,64})\/video\/([1-9]\d{14,19})\/$/.exec(path);
  if (!post) return;
  const [, username, id] = post;
  const maxBytes = 150 * 1024 * 1024;
  const jobs = globalThis.bluebeanTikTokJobs ??= new Map();
  if (jobs.has(id)) {
    jobs.get(id).remind();
    return;
  }

  function notice() {
    const host = document.createElement('div');
    const shadow = host.attachShadow({mode: 'closed'});
    const box = document.createElement('div');
    const label = document.createElement('span');
    const cancel = document.createElement('button');
    const position = [0,1].find(n => ![...jobs.values()].some(j => j.position === n)) ?? 2;
    const style = document.createElement('style');
    style.textContent = ':host{all:initial!important;position:fixed!important;' +
      'bottom:' + (22 + position * 68) + 'px!important;right:20px!important;z-index:2147483647!important;pointer-events:none!important}' +
      'div{display:flex;align-items:center;gap:14px;max-width:min(470px,82vw);' +
      'padding:12px 16px;border:1px solid #ffffff24;border-radius:12px;color:#fff;' +
      'background:#182333f5;box-shadow:0 6px 24px #0003;font:14px/20px system-ui,sans-serif}' +
      'button{all:unset;color:#8ddcff;cursor:pointer;pointer-events:auto;font:inherit;white-space:nowrap}' +
      'button:hover{text-decoration:underline}button:focus-visible{outline:2px solid #8ddcff}';
    box.setAttribute('role', 'status');
    cancel.type = 'button';
    cancel.textContent = '取消';
    box.append(label, cancel);
    shadow.append(style, box);
    document.documentElement.append(host);
    function update(message) { label.textContent = message; }
    function finish(message) {
      cancel.remove();
      update(message);
      setTimeout(() => host.remove(), 4200);
    }
    function remind() {
      box.animate([{opacity: .4}, {opacity: 1}], {duration: 350});
    }
    return {position, update, finish, cancel, remind, host};
  }
  const ui = notice();
  if (jobs.size >= 2) {
    ui.finish('已有两个视频正在下载，请稍后再试');
    return;
  }
  jobs.set(id, ui);
  const controller = new AbortController();
  const {signal} = controller;
  const stop = () => controller.abort();
  const leave = () => { stop(); ui.host.remove(); };
  addEventListener('pagehide', leave, {once: true});
  ui.cancel.addEventListener('click', event => {
    if (event.isTrusted) stop();
  });

  class DownloadError extends Error {}
  function fail(message) { throw new DownloadError(message); }
  function allowedMedia(url) {
    return url.protocol === 'https:' && !url.port && !url.username && !url.password &&
      ['tiktok.com', 'tiktokcdn.com', 'tiktokcdn-us.com', 'tiktokcdn-eu.com',
       'tiktokv.com'].some(d => url.hostname === d || url.hostname.endsWith('.' + d));
  }
  async function get(url, limit, isVideo) {
    const timeout = AbortSignal.timeout(isVideo ? 120000 : 30000);
    const response = await fetch(url, {
      credentials: url.hostname.endsWith('.tiktok.com') ? 'include' : 'omit',
      cache: 'no-store', redirect: 'error', referrerPolicy: 'strict-origin',
      signal: AbortSignal.any([signal, timeout])
    });
    if (response.status !== 200 || !response.body) {
      if ([401,403].includes(response.status)) fail('无法访问作品，请确认视频已公开并可正常播放');
      if (response.status === 429) fail('请求过于频繁，请稍后再试');
      fail('下载失败，HTTP ' + response.status);
    }
    const type = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
    if (isVideo ? !['video/mp4', 'application/octet-stream'].includes(type)
                : type !== 'text/html') {
      fail('未收到有效的作品内容，请检查是否需要登录或验证');
    }
    const total = response.headers.has('content-encoding') ? 0 :
      Number(response.headers.get('content-length')) || 0;
    const large = isVideo ? '视频超过 150 MiB，已停止下载' : '作品页面过大，已停止解析';
    if (total > limit) fail(large);
    let count = 0, lastUpdate = 0;
    // Stream to Chromium's blob storage. Do not build an array of all chunks
    // or expose signed URLs and video bytes on the site's window.
    const stream = response.body.pipeThrough(new TransformStream({
      transform(chunk, sink) {
        count += chunk.byteLength;
        if (count > limit) fail(large);
        if (isVideo && performance.now() - lastUpdate > 150) {
          lastUpdate = performance.now();
          const amount = total ? Math.min(100, Math.floor(count / total * 100)) + '%'
                               : (count / 1048576).toFixed(1) + ' MiB';
          ui.update('正在下载 · ' + id.slice(-6) + ' · ' + amount);
        }
        sink.enqueue(chunk);
      }
    }));
    const blob = await new Response(stream).blob();
    if (!count || blob.size !== count || (total && total !== count))
      fail('文件接收不完整，请重试');
    return blob;
  }

  // Reject truncated files and HTML masquerading as MP4. Walk container
  // boundaries, not marker strings inside the compressed media payload.
  async function verifyMovie(blob) {
    const invalid = () => fail('视频文件不完整或格式异常，未保存');
    function boxHeader(view, offset, limit) {
      if (limit - offset < 8) invalid();
      const type = view.getUint32(offset + 4);
      let size = view.getUint32(offset);
      const header = size === 1 ? 16 : 8;
      if (limit - offset < header) invalid();
      if (size === 1) size = Number(view.getBigUint64(offset + 8));
      else if (size === 0) size = limit - offset;
      if (size < header || size > limit - offset) invalid();
      return {type, data: offset + header, end: offset + size};
    }
    let index = 0, count = 0, video = false, audio = false, media = false;
    while (index < blob.size) {
      signal.throwIfAborted();
      if (++count > 512) invalid();
      const bytes = await blob.slice(index, index + 16).arrayBuffer();
      const top = boxHeader(new DataView(bytes), 0, blob.size - index);
      if (!index && (top.type !== 0x66747970 || top.end < 16)) invalid(); // ftyp
      if (top.type === 0x6d646174 && top.end > top.data) media = true; // mdat
      if (top.type === 0x6d6f6f76) { // moov
        if (top.end - top.data > 8 * 1024 * 1024) invalid();
        const movie = new DataView(await blob.slice(index + top.data, index + top.end).arrayBuffer());
        let children = 0;
        function visit(start, end, depth) {
          while (start < end) {
            if (++children > 4096) invalid();
            const box = boxHeader(movie, start, end);
            if ((depth === 0 && box.type === 0x7472616b) ||  // trak
                (depth === 1 && box.type === 0x6d646961)) {  // mdia
              visit(box.data, box.end, depth + 1);
            } else if (depth === 2 && box.type === 0x68646c72) { // hdlr
              if (box.end - box.data < 12) invalid();
              const kind = movie.getUint32(box.data + 8);
              if (kind === 0x76696465) video = true; // vide
              if (kind === 0x736f756e) audio = true; // soun
            }
            start = box.end;
          }
        }
        visit(0, movie.byteLength, 0);
      }
      index += top.end;
    }
    if (!media || !video) invalid();
    if (!audio) fail('视频缺少音轨，未保存');
  }

  try {
    ui.update('正在获取 TikTok 视频 · ' + id.slice(-6));
    const detail = new URL(path + '?lang=en', 'https://www.tiktok.com');
    const html = await (await get(detail, 8 * 1024 * 1024, false)).text();
    const match = /<script\b[^>]*\bid=["']__UNIVERSAL_DATA_FOR_REHYDRATION__["'][^>]*>([\s\S]*?)<\/script\s*>/i.exec(html);
    if (!match) fail('页面没有提供作品信息，请确认视频公开可播放');
    const data = JSON.parse(match[1]).__DEFAULT_SCOPE__?.['webapp.video-detail'];
    const item = data?.itemInfo?.itemStruct;
    if ((data?.statusCode && Number(data.statusCode) !== 0) || !item ||
        item.privateItem || item.secret || item.takeDown || item.author?.privateAccount ||
        item.imagePost || item.isPaidContent || item.isContentClassified)
      fail('仅支持可以公开播放的 TikTok 视频');
    if (item.id !== id) fail('作品编号不匹配，已停止下载');
    const source = item.video?.playAddr;
    if (typeof source !== 'string' || !source || item.video.isWatermark ||
        item.video.hasWatermark || source.length > 16384)
      fail('此作品没有提供可用的原始播放地址');
    const url = new URL(source);
    if (!allowedMedia(url)) fail('无法确认视频来源，已停止下载');
    const author = item.author?.uniqueId || username;
    const name = typeof author === 'string' && /^[a-zA-Z0-9_][a-zA-Z0-9_.]{0,63}$/.test(author)
        ? author : 'TikTok';
    ui.update('正在下载 · ' + id.slice(-6));
    const file = await get(url, maxBytes, true);
    ui.update('正在校验视频 · ' + id.slice(-6));
    await verifyMovie(file);
    signal.throwIfAborted();
    const link = document.createElement('a');
    const local = URL.createObjectURL(file.slice(0, file.size, 'video/mp4'));
    setTimeout(() => URL.revokeObjectURL(local), 30000);
    link.download = name + '_' + id + '.mp4';
    link.href = local;
    link.click();
    ui.finish('已交给浏览器保存，请在下载列表查看');
  } catch (error) {
    if (signal.aborted) ui.finish('已取消下载');
    else if (error instanceof DownloadError) ui.finish(error.message);
    else if (error?.name === 'TimeoutError') ui.finish('视频下载超时，请重试');
    else ui.finish('无法获取视频，请检查网络和作品访问权限');
  } finally {
    stop();
    removeEventListener('pagehide', leave);
    jobs.delete(id);
  }
})
)BBJS";

inline void DownloadTikTokVideo(content::RenderFrameHost* frame,
                                const content::ContextMenuParams& params) {
  auto path = TikTokVideoPath(frame, params);
  if (!path) {
    return;
  }
  frame->ExecuteJavaScriptInIsolatedWorld(
      base::UTF8ToUTF16(base::StrCat(
          {kTikTokDownloadScript, "(", base::GetQuotedJSONString(*path), ")"})),
      {}, ISOLATED_WORLD_ID_CHROME_INTERNAL);
}

}  // namespace bluebean

#endif  // CHROME_BROWSER_RENDERER_CONTEXT_MENU_BLUEBEAN_TIKTOK_DOWNLOAD_H_
