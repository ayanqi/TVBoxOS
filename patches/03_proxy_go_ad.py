#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
补丁 03：util/Proxy.java 实现原来的 TODO —— go=ad 去广告代理入口（备用）
- http://127.0.0.1:9978/proxy?go=ad&url=<编码后的m3u8地址>
- 主列表的每个子列表都改写为 go=ad，任何码率都会去广告；出错回退原始内容
用法：python3 patches/03_proxy_go_ad.py [仓库根目录]
（不传参数时自动查找；已打过补丁会自动跳过，可重复执行）
"""
import os
import re
import sys

PATCH_NAME = "03_proxy_go_ad"
REL_PATH = "app/src/main/java/com/github/tvbox/osc/util/Proxy.java"
MARKER = "public static Object[] adM3u8("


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


AD_BRANCH = re.compile(r'else if \(what\.equals\("ad"\)\) \{\s*//\s*TODO\s*\n\s*return null;\s*\n(\s*)\}')
METHOD_ANCHOR = "    public static Object[] itv("
NEW_METHODS = r'''    /**
     * 新增：去广告代理  http://127.0.0.1:9978/proxy?go=ad&url=<URL编码后的m3u8地址>[&referer=..&ua=..&cookie=..]
     * 1. 主列表（多码率）：把每个子列表地址改写成同样走 go=ad，保证选哪个码率都会去广告（与 OK影视 一致）；
     * 2. 媒体列表：调用 M3u8.purify（配置 rules 优先，再启发式兜底）；
     * 3. 请求带 referer/cookie/origin 时，分片也走本地代理以携带请求头；否则分片直连原站，不增加代理负担；
     * 4. 去广告过程出错时回退为原始内容（地址已补全），不影响播放。
     */
    public static Object[] adM3u8(Map<String, String> params) {
        String url = params.get("url");
        if (url == null || url.length() == 0) return null;
        try {
            url = URLDecoder.decode(url, "UTF-8");
        } catch (Exception ignored) {
        }
        String content;
        String finalUrl;
        Request request = buildRequest(url, params);
        try (Response response = executeRequest(OkGoHelper.ItvClient, request)) {
            if (!response.isSuccessful() || response.body() == null) {
                LOG.e("echo-adM3u8 request failed: " + response.code() + " " + url);
                return null;
            }
            content = response.body().string();
            finalUrl = response.request().url().toString(); // 跟随重定向后的真实地址，用于补全相对路径和匹配规则
        } catch (Exception e) {
            SpiderDebug.log(e);
            return null;
        }
        if (content.startsWith("\ufeff")) content = content.substring(1);

        String result;
        try {
            if (content.contains("#EXT-X-STREAM-INF")) {
                result = rewriteMasterForAd(content, finalUrl, params);
            } else {
                String purified = M3u8.purify(finalUrl, content);
                if (M3u8.currentAdCount > 0) LOG.i("echo-adM3u8 removed " + M3u8.currentAdCount + " segments: " + finalUrl);
                result = purified == null ? content : purified;
                // purify 在安全回退时会返回原文（可能是相对地址），统一补全
                result = needProxySegments(params) ? processM3u8Content(result, finalUrl, params) : absolutizeM3u8(result, finalUrl);
            }
        } catch (Throwable th) {
            LOG.e("echo-adM3u8 purify error: " + th.getMessage());
            result = absolutizeM3u8(content, finalUrl);
        }
        try {
            return new Object[]{200, "application/vnd.apple.mpegurl", new ByteArrayInputStream(result.getBytes("UTF-8"))};
        } catch (Exception e) {
            return null;
        }
    }

    // 新增：主列表中子列表（含音轨等 m3u8 类型的 URI 属性）改写为 go=ad 代理，其余地址补全为绝对地址
    private static String rewriteMasterForAd(String content, String base, Map<String, String> params) throws Exception {
        String[] lines = content.replace("\r\n", "\n").replace('\r', '\n').split("\n", -1);
        StringBuilder sb = new StringBuilder();
        boolean nextIsVariant = false;
        for (String line : lines) {
            String item = line.trim();
            if (item.length() == 0) {
                sb.append(line).append("\n");
            } else if (item.startsWith("#")) {
                Matcher matcher = URI_ATTR.matcher(line);
                StringBuffer buffer = new StringBuffer();
                while (matcher.find()) {
                    String abs = resolveUrl(base, matcher.group(1));
                    String value = isM3u8Url(abs) && !item.toUpperCase().startsWith("#EXT-X-KEY") ? adProxyUrl(abs, params) : abs;
                    matcher.appendReplacement(buffer, Matcher.quoteReplacement("URI=\"" + value + "\""));
                }
                matcher.appendTail(buffer);
                sb.append(buffer).append("\n");
                nextIsVariant = item.startsWith("#EXT-X-STREAM-INF");
            } else {
                String abs = resolveUrl(base, item);
                sb.append(nextIsVariant || isM3u8Url(abs) ? adProxyUrl(abs, params) : abs).append("\n");
                nextIsVariant = false;
            }
        }
        return sb.toString();
    }

    // 新增：生成 go=ad 代理地址，并带上请求头参数
    private static String adProxyUrl(String absUrl, Map<String, String> params) throws Exception {
        return ControlManager.get().getAddress(true) + "proxy?go=ad" + headerQuery(params) + "&url=" + URLEncoder.encode(absUrl, "UTF-8");
    }

    // 新增：请求里显式带了 referer/cookie/origin 时，分片需要走代理才能带上这些头
    private static boolean needProxySegments(Map<String, String> params) {
        if (params == null) return false;
        String[] keys = {"referer", "Referer", "cookie", "Cookie", "origin", "Origin"};
        for (String key : keys) {
            String value = params.get(key);
            if (value != null && value.length() > 0) return true;
        }
        return false;
    }

    // 新增：把 m3u8 中的分片地址和 URI 属性补全为绝对地址
    private static String absolutizeM3u8(String content, String base) {
        String[] lines = content.replace("\r\n", "\n").replace('\r', '\n').split("\n", -1);
        StringBuilder sb = new StringBuilder();
        for (String line : lines) {
            String item = line.trim();
            if (item.length() == 0) {
                sb.append(line).append("\n");
            } else if (item.startsWith("#")) {
                Matcher matcher = URI_ATTR.matcher(line);
                StringBuffer buffer = new StringBuffer();
                while (matcher.find()) {
                    matcher.appendReplacement(buffer, Matcher.quoteReplacement("URI=\"" + resolveUrl(base, matcher.group(1)) + "\""));
                }
                matcher.appendTail(buffer);
                sb.append(buffer).append("\n");
            } else {
                sb.append(resolveUrl(base, item)).append("\n");
            }
        }
        return sb.toString();
    }

    // 新增：相对地址解析，兼容 //host/path 和 ://host/path 写法
    private static String resolveUrl(String base, String url) {
        if (url == null) return "";
        url = url.trim();
        if (url.startsWith("http://") || url.startsWith("https://") || url.startsWith("data:") || url.startsWith("blob:")) return url;
        try {
            URI baseUri = new URI(base.trim());
            if (url.startsWith("://")) return baseUri.getScheme() + url;
            if (url.startsWith("//")) return baseUri.getScheme() + ":" + url;
            return baseUri.resolve(url.replace(" ", "%20")).toString();
        } catch (Exception e) {
            return url;
        }
    }

'''


def main():
    path = find_target()
    text, newline, bom = read_text(path)
    if MARKER in text:
        print("[跳过] %s：已打过补丁" % PATCH_NAME)
        return
    # 1. go=ad 分支调用 adM3u8
    matches = AD_BRANCH.findall(text)
    if len(matches) != 1:
        fail("go=ad 分支：定位到 %d 处（应为 1 处）" % len(matches))
    def repl(m):
        indent = m.group(1)
        return ('else if (what.equals("ad")) {\n' + indent + '    // 修改：实现原来的 TODO，去广告代理入口\n'
                + indent + '    return adM3u8(params);\n' + indent + '}')
    text = AD_BRANCH.sub(repl, text, count=1)
    # 2. 新增 adM3u8 等方法
    text = replace_once(text, METHOD_ANCHOR, NEW_METHODS + METHOD_ANCHOR, "插入 adM3u8 方法")
    write_text(path, text, newline, bom)
    print("[完成] %s -> %s" % (PATCH_NAME, path))


if __name__ == "__main__":
    main()
