#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
补丁 04：VodController.java 播放前去广告流程
- 用重定向后的真实地址补全分片地址，规则仍按原始域名匹配
- 去掉 BOM/开头空白再判断；子列表地址不要求 .m3u8 结尾；主列表嵌套最多跟进 3 层
- 下载与去广告移到后台线程，避免电视盒子卡顿
用法：python3 patches/04_vodcontroller_m3u8.py [仓库根目录]
（不传参数时自动查找；已打过补丁会自动跳过，可重复执行）
"""
import os
import re
import sys

PATCH_NAME = "04_vodcontroller_m3u8"
REL_PATH = "app/src/main/java/com/github/tvbox/osc/player/controller/VodController.java"
MARKER = "private void fetchM3u8("


def fail(msg):
    print("[补丁失败] %s：%s" % (PATCH_NAME, msg))
    print("  说明：源码可能已被改动，与补丁编写时的版本不一致，请检查后再执行。")
    sys.exit(1)


def find_target():
    """查找目标文件：依次尝试 命令行参数 / 当前目录 / GITHUB_WORKSPACE / 脚本上一级目录，并逐级向上查找。"""
    starts = []
    if len(sys.argv) > 1:
        starts.append(sys.argv[1])
    # 中文备注：当前目录优先于 GITHUB_WORKSPACE，避免 Action 中误改补丁仓库自身的源码（应改 upstream）
    starts.append(os.getcwd())
    if os.environ.get("GITHUB_WORKSPACE"):
        starts.append(os.environ["GITHUB_WORKSPACE"])
    starts.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    for start in starts:
        d = os.path.abspath(start)
        while True:
            p = os.path.join(d, REL_PATH)
            if os.path.isfile(p):
                return p
            parent = os.path.dirname(d)
            if parent == d:
                break
            d = parent
    fail("找不到文件 " + REL_PATH)


def read_text(path):
    """读取文件，记录 BOM 和换行符（仓库为 CRLF 时保持 CRLF），统一成 \\n 处理。"""
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline, bom


def write_text(path, text, newline, bom):
    data = text.replace("\n", newline).encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    with open(path, "wb") as f:
        f.write(data)


def replace_once(text, old, new, what):
    count = text.count(old)
    if count != 1:
        fail("%s：定位文本出现 %d 次（应为 1 次）" % (what, count))
    return text.replace(old, new)


def replace_between(text, start, end, new, what, must_contain=None):
    """把 [start, end) 区间替换为 new；start 必须唯一，end 取 start 之后的第一次出现。"""
    if text.count(start) != 1:
        fail("%s：起始定位文本出现 %d 次（应为 1 次）" % (what, text.count(start)))
    a = text.index(start)
    b = text.find(end, a)
    if b < 0:
        fail("%s：找不到结束定位文本" % what)
    if must_contain and must_contain not in text[a:b]:
        fail("%s：区间内容与预期不符" % what)
    return text[:a] + new + text[b:]


BLOCK_START = "    public void playM3u8(final String url, final HashMap<String, String> headers) {"
BLOCK_END = "    private String resolveForwardUrl(String baseUrl, String line) {"
NEW_BLOCK = r'''    // 新增：主列表最多向下跟进的层数（主列表里套主列表的情况）
    private static final int MAX_M3U8_FORWARD_DEPTH = 3;

    // 新增：后台线程处理 m3u8 的结果
    private static class M3u8Result {
        String sourceUrl = "";   // 本次请求的地址
        String finalUrl = "";    // 跟随重定向后的真实地址
        String content = "";     // 原始内容（已去 BOM 和开头空白）
        String purified;         // 去广告后的内容
        int adCount;             // 删除的广告分片数
        String forwardUrl = "";  // 主列表时选中的子列表地址
    }

    public void playM3u8(final String url, final HashMap<String, String> headers) {
        if(url.contains("url=")){
            listener.startPlayUrl(url, headers);
            return;
        }
        OkGo.getInstance().cancelTag("m3u8-1");
        OkGo.getInstance().cancelTag("m3u8-2");
        final HttpHeaders okGoHeaders = new HttpHeaders();
        if (headers != null) {
            for (Map.Entry<String, String> entry : headers.entrySet()) {
                okGoHeaders.put(entry.getKey(), entry.getValue());
            }
        }
        // 修改：下载、跟进子列表、去广告统一由 fetchM3u8 处理
        fetchM3u8(url, url, headers, okGoHeaders, 0);
    }

    /**
     * 修改：合并原 playM3u8 / fetchAndProcessForwardUrl 的逻辑。
     * 1. 下载和去广告都在后台线程（convertResponse）执行，原来在主线程执行，大列表在电视盒子上容易卡顿；
     * 2. 记录重定向后的真实地址，用它补全相对路径（原来用请求地址，重定向到其它目录/域名时分片地址会拼错）；
     * 3. 主列表里套主列表时继续向下跟进（最多 3 层），原来只跟进一层；
     * 4. 出错或不是 m3u8 时，与原逻辑一致，回退播放原地址。
     */
    private void fetchM3u8(final String requestUrl, final String originalUrl, final HashMap<String, String> headers,
                           final HttpHeaders okGoHeaders, final int depth) {
        OkGo.<M3u8Result>get(requestUrl)
                .tag(depth == 0 ? "m3u8-1" : "m3u8-2")
                .headers(okGoHeaders)
                .execute(new AbsCallback<M3u8Result>() {
                    @Override
                    public M3u8Result convertResponse(okhttp3.Response response) throws Throwable {
                        // 后台线程
                        M3u8Result result = new M3u8Result();
                        result.sourceUrl = requestUrl;
                        result.finalUrl = response.request().url().toString();
                        result.content = trimM3u8Head(response.body() == null ? "" : response.body().string());
                        if (!result.content.startsWith("#EXTM3U")) return result;
                        result.forwardUrl = extractForwardUrl(result.finalUrl, result.content);
                        if (result.forwardUrl.isEmpty()) {
                            result.purified = M3u8.purify(buildPurifyBase(result.finalUrl, originalUrl), result.content);
                            result.adCount = M3u8.currentAdCount;
                        }
                        return result;
                    }

                    @Override
                    public void onSuccess(Response<M3u8Result> response) {
                        M3u8Result result = response.body();
                        if (result == null || !result.content.startsWith("#EXTM3U")) {
                            listener.startPlayUrl(depth == 0 ? requestUrl : originalUrl, headers);
                            return;
                        }
                        if (!result.forwardUrl.isEmpty()) {
                            if (depth + 1 >= MAX_M3U8_FORWARD_DEPTH) {
                                LOG.i("echo-m3u8 嵌套层数过多，直接播放原地址");
                                listener.startPlayUrl(originalUrl, headers);
                                return;
                            }
                            LOG.i("echo-m3u8 主列表，跟进子列表: " + result.forwardUrl);
                            fetchM3u8(result.forwardUrl, originalUrl, headers, okGoHeaders, depth + 1);
                            return;
                        }
                        LOG.i(depth == 0 ? "echo-m3u81-to-play" : "echo-m3u82-to-play");
                        applyPurifyResult(result, headers);
                    }

                    @Override
                    public void onError(Response<M3u8Result> response) {
                        super.onError(response);
                        LOG.e("echo-m3u8请求错误" + (depth + 1) + ": " + response.getException());
                        listener.startPlayUrl(originalUrl, headers);
                    }
                });
    }

    // 修改：原 processM3u8Content，判断逻辑不变，改为使用后台线程算好的结果
    private void applyPurifyResult(M3u8Result result, HashMap<String, String> headers) {
        RemoteServer.m3u8Content = result.purified;
        if (result.purified == null || result.adCount == 0) {
            LOG.i("echo-m3u8内容解析：未检测到广告");
            listener.startPlayUrl(result.sourceUrl, headers);
        } else {
            String proxyUrl = ControlManager.get().getAddress(true) + "proxyM3u8";
            listener.onM3u8ProxyUrl(proxyUrl, result.sourceUrl);
            listener.startPlayUrl(proxyUrl, headers);
            Toast.makeText(getContext(), "已移除视频广告 " + result.adCount + " 条", Toast.LENGTH_SHORT).show();
        }
    }

    /**
     * 新增：生成传给 M3u8.purify 的地址。
     * 用重定向后的真实地址补全相对路径；若发生了重定向，把原始地址放在 # 片段里，
     * 让配置 rules 仍能按原始域名命中（相对路径解析会忽略基地址的 # 片段，不影响分片地址）。
     */
    private static String buildPurifyBase(String finalUrl, String originalUrl) {
        if (finalUrl == null || finalUrl.isEmpty()) return originalUrl;
        if (originalUrl == null || originalUrl.isEmpty() || finalUrl.equals(originalUrl)) return finalUrl;
        String base = finalUrl;
        int hash = base.indexOf('#');
        if (hash >= 0) base = base.substring(0, hash);
        return base + "#" + originalUrl;
    }

    // 新增：去掉 BOM 和开头空白，原来带 BOM 的 m3u8 会被当成非 m3u8，直接跳过去广告
    private static String trimM3u8Head(String content) {
        if (content == null) return "";
        int i = 0;
        while (i < content.length() && (content.charAt(i) == '\ufeff' || content.charAt(i) <= ' ')) i++;
        return i == 0 ? content : content.substring(i);
    }

    // 修改：不再限制只看前 50 行；#EXT-X-STREAM-INF 后的第一个地址行即子列表（不要求以 .m3u8 结尾）
    private String extractForwardUrl(String baseUrl, String content) {
        String[] lines = content.split("\\r?\\n");
        for (int i = 0; i < lines.length; i++) {
            String line = lines[i].trim();
            if (line.startsWith("#EXT-X-STREAM-INF")) {
                for (int j = i + 1; j < lines.length; j++) {
                    String targetLine = lines[j].trim();
                    if (targetLine.isEmpty()) continue;
                    if (isValidM3u8Line(targetLine)) {
                        return resolveForwardUrl(baseUrl, targetLine);
                    }
                    break;
                }
            }
        }
        return "";
    }

    // 修改：子列表地址不一定以 .m3u8 结尾（如 index.php?id=1），非注释行即视为子列表地址
    private boolean isValidM3u8Line(String line) {
        return !line.startsWith("#");
    }

    private String getBasePath(String url) {
        int ilast = url.lastIndexOf('/');
        return url.substring(0, ilast + 1);
    }

'''


def main():
    path = find_target()
    text, newline, bom = read_text(path)
    if MARKER in text:
        print("[跳过] %s：已打过补丁" % PATCH_NAME)
        return
    text = replace_between(text, BLOCK_START, BLOCK_END, NEW_BLOCK, "playM3u8 ~ getBasePath 段", "processM3u8Content")
    write_text(path, text, newline, bom)
    print("[完成] %s -> %s" % (PATCH_NAME, path))


if __name__ == "__main__":
    main()
