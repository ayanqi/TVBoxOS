#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
补丁 02：ApiConfig.java 的 rules 解析容错
- host/hosts/rule/filter/regex/script 兼容字符串和数组写法
- 单条规则写错只跳过该条，不再导致“配置解析失败”
- 每次加载配置都先清空旧规则；嗅探规则写入方式与原逻辑一致
用法：python3 patches/02_apiconfig_rules.py [仓库根目录]
（不传参数时自动查找；已打过补丁会自动跳过，可重复执行）
"""
import os
import re
import sys

PATCH_NAME = "02_apiconfig_rules"
REL_PATH = "app/src/main/java/com/github/tvbox/osc/api/ApiConfig.java"
MARKER = "private void loadVideoRules("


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


RULES_START = "        //video parse rule for host\n        if (infoJson.has(\"rules\")) {\n"
RULES_END = "        if (infoJson.has(\"doh\")) {"
NEW_RULES_HEAD = r'''        // 修改：无论新配置有没有 rules，都先清空旧规则，避免切换配置后沿用上一个配置的广告规则
        VideoParseRuler.clearRule();
        //video parse rule for host
        if (infoJson.has("rules") && infoJson.get("rules").isJsonArray()) {
            // 修改：规则解析抽成方法，单条规则出错只跳过该条，不再导致整个配置解析失败
            loadVideoRules(infoJson.getAsJsonArray("rules"));
        }

'''

METHOD_ANCHOR = "    private void loadDefaultConfig() {"
NEW_METHODS = r'''    /**
     * 新增：解析配置中的 rules（兼容 OK影视 写法）。
     * 1. host / hosts / rule / filter / regex / script 同时兼容字符串和数组写法；
     * 2. 单条规则格式错误时只跳过该条并记日志（原来会抛异常导致整个配置解析失败）；
     * 3. 写入方式与原逻辑保持一致：每条规则对象的 rule/filter 作为一个独立规则组写入
     *    （VideoParseRuler 中组内为“且”、组间为“或”），不合并，避免改变嗅探判定结果。
     */
    private void loadVideoRules(JsonArray rules) {
        int adRegexCount = 0;
        int skipped = 0;
        for (JsonElement oneHostRule : rules) {
            try {
                if (oneHostRule == null || !oneHostRule.isJsonObject()) {
                    skipped++;
                    continue;
                }
                JsonObject obj = oneHostRule.getAsJsonObject();
                //嗅探过滤规则
                if (obj.has("host")) {
                    for (String host : jsonStrings(obj.get("host"))) {
                        if (obj.has("rule")) {
                            ArrayList<String> rule = new ArrayList<>(jsonStrings(obj.get("rule")));
                            if (rule.size() > 0) {
                                VideoParseRuler.addHostRule(host, rule);
                            }
                        }
                        if (obj.has("filter")) {
                            ArrayList<String> filter = new ArrayList<>(jsonStrings(obj.get("filter")));
                            if (filter.size() > 0) {
                                VideoParseRuler.addHostFilter(host, filter);
                            }
                        }
                    }
                }
                List<String> hosts = jsonStrings(obj.get("hosts"));
                //广告过滤规则
                if (!hosts.isEmpty() && obj.has("regex")) {
                    ArrayList<String> rule = new ArrayList<>();
                    ArrayList<String> ads = new ArrayList<>();
                    for (String regex : jsonStrings(obj.get("regex"))) {
                        if (M3u8.isAd(regex)) ads.add(regex);
                        else rule.add(regex);
                    }
                    adRegexCount += ads.size();
                    for (String host : hosts) {
                        // 与原逻辑一致：rule 即使为空也写入（保持原有嗅探行为）
                        VideoParseRuler.addHostRule(host, new ArrayList<>(rule));
                        VideoParseRuler.addHostRegex(host, new ArrayList<>(ads));
                    }
                }
                //嗅探脚本规则 如 click
                if (!hosts.isEmpty() && obj.has("script")) {
                    ArrayList<String> scripts = new ArrayList<>(jsonStrings(obj.get("script")));
                    for (String host : hosts) {
                        VideoParseRuler.addHostScript(host, new ArrayList<>(scripts));
                    }
                }
            } catch (Throwable th) {
                skipped++;
                LOG.e("echo-skip bad rule: " + oneHostRule + ", " + th.getMessage());
            }
        }
        LOG.i("echo-rules loaded: adRegexHosts=" + VideoParseRuler.getHostsRegex().size() + ", adRegex=" + adRegexCount + ", skipped=" + skipped);
    }

    // 新增：把 JSON 字段统一读成字符串列表（字符串 / 数组都支持，空值忽略）
    private static List<String> jsonStrings(JsonElement element) {
        List<String> list = new ArrayList<>();
        if (element == null || element.isJsonNull()) return list;
        if (element.isJsonArray()) {
            for (JsonElement one : element.getAsJsonArray()) {
                if (one == null || !one.isJsonPrimitive()) continue;
                String value = one.getAsString().trim();
                if (!value.isEmpty()) list.add(value);
            }
        } else if (element.isJsonPrimitive()) {
            String value = element.getAsString().trim();
            if (!value.isEmpty()) list.add(value);
        }
        return list;
    }

'''

# 可选：你贴出的源码中 loadLiveApi 有一处 "{){)"，无法编译；仓库中若存在则修正，不存在则忽略
TYPO_OLD = 'if(!url.startsWith("http://127.0.0.1")){){)'
TYPO_NEW = 'if(!url.startsWith("http://127.0.0.1")){'


def main():
    path = find_target()
    text, newline, bom = read_text(path)
    if MARKER in text:
        print("[跳过] %s：已打过补丁" % PATCH_NAME)
        return
    # 1. 替换 rules 解析段
    text = replace_between(text, RULES_START, RULES_END, NEW_RULES_HEAD, "rules 解析段", "VideoParseRuler.addHostRegex")
    # 2. 新增 loadVideoRules / jsonStrings 方法
    text = replace_once(text, METHOD_ANCHOR, NEW_METHODS + METHOD_ANCHOR, "插入 loadVideoRules 方法")
    # 3. 可选修正
    if TYPO_OLD in text:
        text = text.replace(TYPO_OLD, TYPO_NEW)
        print("  已修正 loadLiveApi 中的 {){) 语法错误")
    write_text(path, text, newline, bom)
    print("[完成] %s -> %s" % (PATCH_NAME, path))


if __name__ == "__main__":
    main()
