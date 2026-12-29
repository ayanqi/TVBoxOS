#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
补丁 01：增强 M3u8.java 去广告逻辑（整文件替换）——v2
- v2 新增：孤立短块＋佐证（非凡系哈希命名棋牌广告）、密钥三明治、假分片、adjump 路径关键词、整体删除上限降到 30%
- 配置 rules 规则最先执行，与 OK影视 一致；合并所有命中域名的规则；坏正则跳过
- 修复片头广告删除时文件头/KEY 丢失、孤立 CUE-IN 误删、CUE-OUT 未闭合删到结尾、?ad=0 误判等问题
- 新增序号断档、片头广告识别，非强特征判定加时长上限
用法：python3 patches/01_m3u8_purify.py [仓库根目录]
（不传参数时自动查找；已打过补丁会自动跳过，可重复执行）
"""
import os
import re
import sys

PATCH_NAME = "01_m3u8_purify"
REL_PATH = "app/src/main/java/com/github/tvbox/osc/util/M3u8.java"
MARKER = "去广告增强 v2"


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


NEW_CONTENT = r'''package com.github.tvbox.osc.util;

import static com.github.tvbox.osc.util.RegexUtils.getPattern;

import com.google.android.exoplayer2.util.UriUtil;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;


/**
 * @author asdfgh, FongMi
 * Based on FongMi/TV.
 * https://github.com/FongMi/TV
 *
 * 增强版修改说明（标记为“修复/新增/修改”的地方为本次改动）：
 * 1. 修复：删除片头广告组时连带删除了文件头（#EXTM3U 等）和 KEY，导致整次去广告被回滚
 * 2. 修复：孤立的 #EXT-X-CUE-IN 会把后面一片正片当广告删掉
 * 3. 修复：#EXT-X-CUE-OUT 没有闭合时会一直删到文件结尾；现在按 DURATION 精确删除，无时长且过长则回滚
 * 4. 修复：广告关键词匹配了查询参数（如 ?ad=0），导致整片被判广告后回滚；现在只匹配地址路径，广告域名只匹配主机名
 * 5. 修复：#EXT-X-DATERANGE 广告标签被计入删除分片数，统计不准
 * 6. 新增：序号断档识别（前后正片序号首尾相接，中间插入的短组即广告）
 * 7. 新增：片头广告识别（正片从 0/1 号开始，前面的短组目录或命名不同）
 * 8. 新增：所有“非强特征”判定都加了时长上限，防止换 CDN 的长段正片被误删
 * 9. 新增：主播放列表（多码率）不做去广告，只补全相对地址
 * 10. 修改：配置 rules 广告规则最先执行（与 OK影视 一致），再执行启发式兜底
 * 11. 修复：getRegex 命中第一个域名就停止，多个规则域名同时命中时只用到其中一个；现在合并所有命中域名的规则
 *
 * 去广告增强 v2（思路参考 GitHub cmj4088/m3u8-ad-filter，宁可漏删、不误删正片）：
 * 12. 新增（规则D）：孤立短块＋佐证——被 DISCONTINUITY 包裹的中间块，≤10 片且 <90 秒，其余块都 ≥30 秒，
 *     并且满足至少一条佐证（帧率小数不同 / 小数位数不同 / 分片地址重复 / 时长均匀 / 命名形状不同）才删除
 * 13. 新增（规则E）：密钥三明治——METHOD=NONE 的不加密区段夹在两段加密区段之间，且 ≤90 秒，判为插入广告
 * 14. 新增（规则F）：假分片——EXTINF 小于 0.1 秒且地址重复的分片
 * 15. 修改（规则A）：广告路径关键词增加 adjump（暴风系）
 * 16. 修改：整体删除上限由 50% 降为 30%，超过则整份放弃、返回原文
 */
public class M3u8 {
    private static final String TAG_DISCONTINUITY = "#EXT-X-DISCONTINUITY";
    private static final String TAG_MEDIA_DURATION = "#EXTINF";
    private static final String TAG_ENDLIST = "#EXT-X-ENDLIST";
    private static final String TAG_KEY = "#EXT-X-KEY";
    private static final String TAG_MAP = "#EXT-X-MAP";
    private static final String TAG_CUE_OUT = "#EXT-X-CUE-OUT";
    private static final String TAG_CUE_IN = "#EXT-X-CUE-IN";
    private static final String TAG_DATERANGE = "#EXT-X-DATERANGE";

    private static final Pattern REGEX_X_DISCONTINUITY = Pattern.compile("#EXT-X-DISCONTINUITY[\\s\\S]*?(?=#EXT-X-DISCONTINUITY|$)");
    private static final Pattern REGEX_MEDIA_DURATION = Pattern.compile(TAG_MEDIA_DURATION + ":([\\d\\.]+)\\b");
    private static final Pattern REGEX_URI = Pattern.compile("URI=\"(.+?)\"");

    // 增强：广告片段 URL 特征识别（去广告接口常用规则）
    private static final Pattern REGEX_AD_SEGMENT_URI = Pattern.compile("(?i)(^|[/?&=_.-])(ads?|adv|adjump|advert(ise(ment)?)?|commercial|preroll|pre-roll|midroll|mid-roll|postroll|post-roll|sponsor|scte|vast|vmap|interstitial|bumper)([/?&=_.-]|$)");

    // 增强：广告域名特征（常见广告CDN）
    private static final String[] AD_DOMAIN_KEYWORDS = {
        "adservice", "adserver", "adsystem", "doubleclick", "googlesyndication",
        "advertising", "2mdn.net", "moatads", "scorecardresearch", "quantserve"
    };

    private static final int MAX_FRAME_RATE_AD_BLOCK_SIZE = 12;
    private static final Map<Integer, Set<BigDecimal>> FRAME_RATE_FEATURES = prepareFrameRateFeatures();

    // 新增：非强特征（换域名、换目录、序号断档等）判定广告组时的最大时长（秒），超过视为正片
    private static final double MAX_AD_GROUP_SECONDS = 180;
    // 新增：没有时长信息时，按分片数限制
    private static final int MAX_AD_GROUP_SEGMENTS_NO_DURATION = 30;
    // 新增：CUE-OUT 没写时长且迟迟没有 CUE-IN 时，超过此时长视为标签误用，回滚不删
    private static final double MAX_CUE_BREAK_SECONDS = 300;
    // 新增：读取 CUE-OUT 的广告时长，兼容 #EXT-X-CUE-OUT:30 / DURATION=30 / Duration=30
    private static final Pattern REGEX_CUE_DURATION = Pattern.compile("(?i)(?:DURATION=|#EXT-X-CUE-OUT:)\\s*([\\d.]+)");
    private static final Pattern REGEX_CUE_ELAPSED = Pattern.compile("(?i)ELAPSEDTIME=\\s*([\\d.]+)");
    // 新增：取文件名中最后一段数字作为分片序号
    private static final Pattern REGEX_LAST_NUMBER = Pattern.compile("(\\d+)(?!.*\\d)");
    private static final Pattern REGEX_DIGITS = Pattern.compile("\\d+");
    // 新增：16 位以上纯字母数字的文件名视为哈希名，不比较命名形状
    private static final Pattern REGEX_HASH_NAME = Pattern.compile("(?=.*\\d)(?=.*[a-zA-Z])[0-9a-zA-Z]{16,}");

    public static int currentAdCount;

    public static boolean isAd(String regex) {
        return regex.contains(TAG_DISCONTINUITY) || regex.contains(TAG_MEDIA_DURATION) || regex.contains(TAG_ENDLIST) || regex.contains(TAG_KEY) || regex.contains(TAG_CUE_OUT) || regex.contains(TAG_CUE_IN) || regex.contains(TAG_DATERANGE) || M3u8.isDouble(regex);
    }

    public static String purify(String tsUrlPre, String m3u8content) {
// LOG.i("echo-fixAdM3u8 m3u8content: " +m3u8content);
        long start = System.currentTimeMillis();
        currentAdCount = 0;
        if (null == m3u8content || m3u8content.length() == 0) return null;
        if (m3u8content.startsWith("\ufeff")) m3u8content = m3u8content.substring(1);
        // 修复：允许文件开头有空行/空白
        m3u8content = trimLeading(m3u8content);
        if (!m3u8content.startsWith("#EXTM3U")) return null;

        // 新增：主播放列表（多码率）只补全相对地址，不做去广告，避免误删子列表
        if (m3u8content.contains("#EXT-X-STREAM-INF")) {
            LOG.i("echo-fixAdM3u8 master playlist, skip purify");
            return resolveContent(tsUrlPre, m3u8content);
        }

        // Count total segments for final safety check
        int totalSegments = 0;
        String[] lines = m3u8content.split(m3u8content.contains("\r\n") ? "\r\n" : "\n");
        for (String line : lines) {
            if (line.length() > 0 && line.charAt(0) != '#') {
                totalSegments++;
            }
        }

        // 修改：配置里的 rules 是按原始 m3u8 编写的，必须最先执行（与 OK影视 一致），
        // 否则启发式步骤先改动内容（删分片、合并 DISCONTINUITY）后，规则正则可能匹配错位、误删正片
        String base = m3u8content;
        List<String> ads = getRegex(tsUrlPre);
        if (!ads.isEmpty()) {
            String cleaned = clean(resolveContent(tsUrlPre, m3u8content), ads);
            if (currentAdCount > 0) {
                base = normalizeMediaPlaylist(cleaned);
                LOG.i("echo-fixAdM3u8 config rules removed: " + currentAdCount + " segments");
            }
        }

        String result = removeMinorityUrl(tsUrlPre, base);
        if (result != null) result = get(tsUrlPre, result);
        else result = get(tsUrlPre, base);
        result = keepVodEndList(m3u8content, result);

        // Final safety check: if too many segments removed, return original content
        // 修改：整体删除上限由 50% 降为 30%（v2）
        if (totalSegments > 0 && currentAdCount > totalSegments * 0.3) {
            LOG.e("echo-fixAdM3u8 ERROR: removed too many segments " + currentAdCount + "/" + totalSegments + ", using original content");
            currentAdCount = 0;
            result = m3u8content;
        }
        if (currentAdCount > 0 && !isPlayableMediaPlaylist(result)) {
            LOG.e("echo-fixAdM3u8 ERROR: invalid playlist after ad removal, using original content");
            currentAdCount = 0;
            result = m3u8content;
        }

        long cost = System.currentTimeMillis() - start;
        LOG.i("echo-fixAdM3u8 cost: " + cost + "ms, removed: " + currentAdCount + " segments");
// LOG.i("echo-fixAdM3u8 result: " + result );
        return result;
    }

    private static double maxPercent(HashMap<String, Integer> preUrlMap) {
        int maxTimes = 0, totalTimes = 0;
        for (Map.Entry<String, Integer> entry : preUrlMap.entrySet()) {
            if (entry.getValue() > maxTimes) {
                maxTimes = entry.getValue();
            }
            totalTimes += entry.getValue();
        }
        return maxTimes*1.0 / (totalTimes*1.0);
    }

    private static int timesNoAd = 15;
    private static String removeMinorityUrl(String tsUrlPre, String m3u8content) {
        String linesplit = "\n";
        if (m3u8content.contains("\r\n"))
            linesplit = "\r\n";
        String[] lines = m3u8content.split(linesplit);
        int startAdCount = currentAdCount; // 新增：记录进入本步骤前已删除的数量（规则删除的部分）

        // Count total segments for safety check
        int totalSegments = 0;
        for (String line : lines) {
            if (line.length() > 0 && line.charAt(0) != '#') {
                totalSegments++;
            }
        }

        // First pass: count normalized media path prefixes.
        HashMap<String, Integer> preUrlMap = new HashMap<>();
        for (String line : lines) {
            if (line.length() == 0 || line.charAt(0) == '#') {
                continue;
            }
            // 修复：去掉查询参数再取前缀，避免 “xxx.ts?t=1.5” 这类地址取错位置
            String absoluteUrl = stripQuery(toAbsoluteUrl(tsUrlPre, line));
            int ilast = absoluteUrl.lastIndexOf('.');
            if (ilast <= 4) {
                continue;
            }
            String preUrl = absoluteUrl.substring(0, ilast - 4);
            Integer cnt = preUrlMap.get(preUrl);
            if (cnt != null) {
                preUrlMap.put(preUrl, cnt + 1);
            } else {
                preUrlMap.put(preUrl, 1);
            }
        }
        if (preUrlMap.size() <= 1) return null;
        boolean domainFiltering = false;
        if (maxPercent(preUrlMap) < 0.8) {
            // Fallback to dominant host filtering.
            preUrlMap.clear();
            for (String line : lines) {
                if (line.length() == 0 || line.charAt(0) == '#') {
                    continue;
                }
                String absoluteUrl = toAbsoluteUrl(tsUrlPre, line);
                if (!absoluteUrl.startsWith("http://") && !absoluteUrl.startsWith("https://")) {
                    return null;
                }
                int ifirst = absoluteUrl.indexOf('/', 9);
                if (ifirst <= 0) {
                    continue;
                }
                String preUrl = absoluteUrl.substring(0, ifirst);
                Integer cnt = preUrlMap.get(preUrl);
                if (cnt != null) {
                    preUrlMap.put(preUrl, cnt + 1);
                } else {
                    preUrlMap.put(preUrl, 1);
                }
            }
            if (preUrlMap.size() <= 1) return null;
            if (maxPercent(preUrlMap) < 0.8) {
                return null;
            }
            boolean allDomainsExceedThreshold = true;
            for (Integer count : preUrlMap.values()) {
                if (count <= 15) {
                    allDomainsExceedThreshold = false;
                    break;
                }
            }
            if (allDomainsExceedThreshold) return null;
            domainFiltering = true;
        }

        // Keep the most common media prefix or host.
        int maxTimes = 0;
        String maxTimesPreUrl = "";
        for (Map.Entry<String, Integer> entry : preUrlMap.entrySet()) {
            if (entry.getValue() > maxTimes) {
                maxTimesPreUrl = entry.getKey();
                maxTimes = entry.getValue();
            }
        }
        if (maxTimes == 0) return null;

        // Diagnostic logging
        LOG.i("echo-fixAdM3u8 URL pattern count: " + preUrlMap.size() + ", maxTimes: " + maxTimes + ", total: " + totalSegments);

        // 新增：先给每个分片打“保留/删除”标记，再把连续删除时长过长的区段恢复（换 CDN 的正片长段）
        List<Boolean> keepList = new ArrayList<>();
        List<Double> durationList = new ArrayList<>();
        double lastDuration = 0;
        boolean inCue = false; // 新增：CUE-OUT 区间内的分片交给 cleanCommonAdMarkers 按时长处理，这里不删
        for (String raw : lines) {
            String item = raw.trim();
            if (item.length() == 0) continue;
            if (item.charAt(0) == '#') {
                if (getExtInfValueStart(item) >= 0) lastDuration = parseExtInfDuration(item).doubleValue();
                else if (item.startsWith(TAG_CUE_IN)) inCue = false;
                else if (isAdBreakStart(item)) inCue = true;
                continue;
            }
            keepList.add(inCue || shouldKeepMediaUrl(stripQuery(toAbsoluteUrl(tsUrlPre, raw)), domainFiltering, maxTimesPreUrl, preUrlMap));
            durationList.add(lastDuration);
            lastDuration = 0;
        }
        restoreLongRemovedRuns(keepList, durationList);

        StringBuilder filtered = new StringBuilder();
        List<String> pendingSegmentTags = new ArrayList<>();
        int mediaIndex = 0;
        for (int i = 0; i < lines.length; ++i) {
            String item = lines[i].trim();
            if (item.length() == 0) {
                if (pendingSegmentTags.isEmpty()) appendLine(filtered, lines[i], linesplit);
                else pendingSegmentTags.add(lines[i]);
                continue;
            }
            if (item.charAt(0) == '#') {
                String output = hasUriAttribute(item) ? resolveUriLine(tsUrlPre, lines[i]) : lines[i];
                if (isSegmentTag(item)) pendingSegmentTags.add(output);
                else {
                    flush(filtered, pendingSegmentTags, linesplit);
                    appendLine(filtered, output, linesplit);
                }
                continue;
            }

            String absoluteUrl = toAbsoluteUrl(tsUrlPre, lines[i]);
            // 修改：使用预先计算好的保留标记
            boolean keep = mediaIndex < keepList.size() ? keepList.get(mediaIndex) : true;
            mediaIndex++;
            if (keep) {
                flush(filtered, pendingSegmentTags, linesplit);
                appendLine(filtered, absoluteUrl, linesplit);
            } else {
                // 修改：删除分片时保留其前面的 DISCONTINUITY，防止删除后时间戳跳变卡顿
                keepDiscontinuityOnly(filtered, pendingSegmentTags, linesplit);
                currentAdCount += 1;
            }
        }

        // 修改：只按本步骤删除的数量判断，回退时恢复到进入前的计数
        if (totalSegments > 0 && currentAdCount - startAdCount > totalSegments * 0.3) {
            LOG.i("echo-fixAdM3u8 suspicious ad count: " + (currentAdCount - startAdCount) + "/" + totalSegments + ", skipping URL filtering");
            currentAdCount = startAdCount; // Reset to avoid affecting subsequent filters
            return null; // Skip this filtering method
        }

        return normalizeMediaPlaylist(filtered.toString());
    }

    /**
     * 新增：连续被判删除的分片如果总时长超过上限，认为是正片换了 CDN/目录，恢复保留。
     */
    private static void restoreLongRemovedRuns(List<Boolean> keepList, List<Double> durationList) {
        int i = 0;
        while (i < keepList.size()) {
            if (keepList.get(i)) {
                i++;
                continue;
            }
            int j = i;
            double seconds = 0;
            while (j < keepList.size() && !keepList.get(j)) {
                seconds += durationList.get(j);
                j++;
            }
            int count = j - i;
            boolean tooLong = seconds > 0 ? seconds > MAX_AD_GROUP_SECONDS : count > MAX_AD_GROUP_SEGMENTS_NO_DURATION;
            if (tooLong) {
                for (int k = i; k < j; k++) keepList.set(k, true);
                LOG.i("echo-fixAdM3u8 minority run too long (" + count + " segs, " + (int) seconds + "s), keep it");
            }
            i = j;
        }
    }

    private static String get(String tsUrlPre, String m3u8Content) {
        String line = resolveContent(tsUrlPre, m3u8Content);
        // 修改：配置规则已在 purify() 开头执行，这里不再重复
        line = cleanCommonAdMarkers(line);
        // 新增（v2）：密钥三明治、假分片
        line = cleanKeySandwich(line);
        line = cleanDummySegments(line);
        if (hasEndList(line) && line.contains(TAG_DISCONTINUITY)) {
            line = cleanDecimalPrecisionGroups(line);
            line = cleanFrameRateGroups(line);
            // 新增（v2）：孤立短块＋佐证，只对点播列表执行
            line = cleanIsolatedShortGroups(line);
        }
        return cleanDiscontinuityGroups(line);
    }

    /**
     * 正片切片的 EXTINF 小数位数通常稳定，广告素材拼接后经常出现另一种精度。
    * 只删除精度完全不同的短块，不处理块内混合精度，避免误删正常切片。
    */
    private static String cleanDecimalPrecisionGroups(String m3u8Content) {
        List<Group> groups = buildDiscontinuityGroups(m3u8Content.split("\\n"));
        if (groups.size() < 2) return m3u8Content;

        Map<Integer, Integer> precisionCounts = new HashMap<>();
        int totalSegments = 0;
        for (Group group : groups) {
            for (String raw : group.lines) {
                int precision = getDecimalPrecision(raw);
                if (precision < 0) continue;
                totalSegments += 1;
                Integer count = precisionCounts.get(precision);
                precisionCounts.put(precision, count == null ? 1 : count + 1);
            }
        }
        if (totalSegments < 8 || precisionCounts.size() < 2) return m3u8Content;

        int majorPrecision = -1;
        int majorCount = 0;
        for (Map.Entry<Integer, Integer> entry : precisionCounts.entrySet()) {
            if (entry.getValue() > majorCount) {
                majorPrecision = entry.getKey();
                majorCount = entry.getValue();
            }
        }
        if (majorPrecision < 0 || majorCount * 1.0 / totalSegments < 0.7) return m3u8Content;

        boolean[] removeGroups = new boolean[groups.size()];
        int removableSegments = 0;
        for (int i = 0; i < groups.size(); i++) {
            Group group = groups.get(i);
            if (i == groups.size() - 1 || group.segmentCount == 0 || group.segmentCount > MAX_FRAME_RATE_AD_BLOCK_SIZE) continue;

            DecimalPrecisionStats stats = getDecimalPrecisionStats(group, majorPrecision);
            if (stats.total > 0 && stats.mismatched == stats.total) {
                removeGroups[i] = true;
                removableSegments += group.segmentCount;
            }
        }

        if (removableSegments == 0 || removableSegments > getAdSegmentLimit(m3u8Content)
                || removableSegments > totalSegments * 0.3) return m3u8Content;

        StringBuilder sb = new StringBuilder();
        int removedBlocks = 0;
        for (int i = 0; i < groups.size(); i++) {
            if (removeGroups[i]) {
                currentAdCount += groups.get(i).segmentCount;
                removedBlocks += 1;
                // 修复：删除组时保留文件头标签和生效的 KEY/MAP
                groups.get(i).appendPreservedTo(sb);
            } else {
                groups.get(i).appendTo(sb);
            }
        }
        LOG.i("echo-fixAdM3u8 decimal precision detected: major=" + majorPrecision + ", blocks=" + removedBlocks + ", removed=" + removableSegments);
        return normalizeMediaPlaylist(sb.toString());
    }

    private static DecimalPrecisionStats getDecimalPrecisionStats(Group group, int majorPrecision) {
        DecimalPrecisionStats stats = new DecimalPrecisionStats();
        for (String raw : group.lines) {
            int precision = getDecimalPrecision(raw);
            if (precision < 0) continue;
            stats.total += 1;
            if (precision != majorPrecision) stats.mismatched += 1;
        }
        return stats;
    }

    private static int getDecimalPrecision(String line) {
        int start = getExtInfValueStart(line);
        if (start < 0) return -1;
        int end = getExtInfValueEnd(line, start);
        int dot = line.indexOf('.', start);
        return dot < 0 || dot >= end ? 0 : end - dot - 1;
    }

    /**
     * 广告通常由不同素材拼接，切片时长的小数部分会呈现不同的帧率特征。
    * 仅对点播播放列表中的短不连续块执行，避免影响直播和正常长片段。
    */
    private static String cleanFrameRateGroups(String m3u8Content) {
        List<Group> groups = buildDiscontinuityGroups(m3u8Content.split("\\n"));
        if (groups.size() < 2) return m3u8Content;

        int masterFrameRate = findDominantFrameRate(groups);
        if (masterFrameRate == 0) return m3u8Content;

        int removableSegments = 0;
        boolean[] removeGroups = new boolean[groups.size()];
        for (int i = 0; i < groups.size(); i++) {
            Group group = groups.get(i);
            if (i == groups.size() - 1 || group.segmentCount == 0 || group.segmentCount > MAX_FRAME_RATE_AD_BLOCK_SIZE) continue;

            FrameRateStats stats = getFrameRateStats(group, masterFrameRate);
            if (stats.mismatched > 0 && stats.mismatched >= stats.matched) {
                removeGroups[i] = true;
                removableSegments += group.segmentCount;
            }
        }

        int segmentLimit = getAdSegmentLimit(m3u8Content);
        if (removableSegments == 0 || removableSegments > segmentLimit) return m3u8Content;

        StringBuilder sb = new StringBuilder();
        int removedBlocks = 0;
        for (int i = 0; i < groups.size(); i++) {
            if (removeGroups[i]) {
                currentAdCount += groups.get(i).segmentCount;
                removedBlocks += 1;
                // 修复：删除组时保留文件头标签和生效的 KEY/MAP
                groups.get(i).appendPreservedTo(sb);
            } else {
                groups.get(i).appendTo(sb);
            }
        }
        LOG.i("echo-fixAdM3u8 frame rate detected: master=" + masterFrameRate + ", blocks=" + removedBlocks + ", removed=" + removableSegments);
        return normalizeMediaPlaylist(sb.toString());
    }

    private static int findDominantFrameRate(List<Group> groups) {
        int count30 = 0;
        int count25 = 0;
        int count24 = 0;
        for (Group group : groups) {
            for (String raw : group.lines) {
                if (getExtInfValueStart(raw) < 0) continue;
                int frameRate = getExclusiveFrameRate(parseExtInfDuration(raw));
                if (frameRate == 30) count30 += 1;
                else if (frameRate == 25) count25 += 1;
                else if (frameRate == 24) count24 += 1;
            }
        }

        int max = Math.max(count30, Math.max(count25, count24));
        if (max < 2) return 0;
        if ((count30 == max ? 1 : 0) + (count25 == max ? 1 : 0) + (count24 == max ? 1 : 0) != 1) return 0;
        return count30 == max ? 30 : (count25 == max ? 25 : 24);
    }

    private static FrameRateStats getFrameRateStats(Group group, int masterFrameRate) {
        FrameRateStats stats = new FrameRateStats();
        for (String raw : group.lines) {
            if (getExtInfValueStart(raw) < 0) continue;
            int frameRate = getExclusiveFrameRate(parseExtInfDuration(raw));
            if (frameRate == masterFrameRate) stats.matched += 1;
            else if (frameRate != 0) stats.mismatched += 1;
        }
        return stats;
    }

    private static int getExclusiveFrameRate(BigDecimal duration) {
        boolean is30 = isFrameAligned(duration, 30);
        boolean is25 = isFrameAligned(duration, 25);
        boolean is24 = isFrameAligned(duration, 24);
        if (is30 && !is25 && !is24) return 30;
        if (is25 && !is30 && !is24) return 25;
        if (is24 && !is30 && !is25) return 24;
        return 0;
    }

    private static boolean isFrameAligned(BigDecimal duration, int frameRate) {
        if (duration == null) return false;
        Set<BigDecimal> features = FRAME_RATE_FEATURES.get(frameRate);
        if (features == null) return false;
        BigDecimal fraction = duration.remainder(BigDecimal.ONE).abs().stripTrailingZeros();
        return features.contains(fraction);
    }

    private static Map<Integer, Set<BigDecimal>> prepareFrameRateFeatures() {
        Map<Integer, Set<BigDecimal>> features = new HashMap<>();
        features.put(30, createFrameRateFeatures(30, true));
        features.put(25, createFrameRateFeatures(25, false));
        features.put(24, createFrameRateFeatures(24, true));
        return features;
    }

    private static Set<BigDecimal> createFrameRateFeatures(int frameRate, boolean includeNtsc) {
        Set<BigDecimal> features = new HashSet<>();
        addFrameRateFeatures(features, frameRate, frameRate);
        if (includeNtsc) addFrameRateFeatures(features, frameRate / 1.001d, frameRate * 10);
        return features;
    }

    private static void addFrameRateFeatures(Set<BigDecimal> features, double frameRate, int maxFrames) {
        BigDecimal rate = BigDecimal.valueOf(frameRate);
        for (int frame = 1; frame <= maxFrames; frame++) {
            BigDecimal fraction = BigDecimal.valueOf(frame).divide(rate, 10, BigDecimal.ROUND_HALF_UP).remainder(BigDecimal.ONE);
            for (int scale = 3; scale <= 6; scale++) {
                BigDecimal value = fraction.setScale(scale, BigDecimal.ROUND_HALF_UP).stripTrailingZeros();
                if (value.compareTo(BigDecimal.ZERO) != 0) features.add(value);
            }
        }
    }

    private static BigDecimal parseExtInfDuration(String line) {
        int start = getExtInfValueStart(line);
        if (start < 0) return BigDecimal.ZERO;
        int end = getExtInfValueEnd(line, start);
        try {
            return new BigDecimal(line.substring(start, end)).stripTrailingZeros();
        } catch (Exception ignored) {
        }
        return BigDecimal.ZERO;
    }

    private static int getExtInfValueStart(String line) {
        if (line == null) return -1;
        int length = line.length();
        int start = 0;
        while (start < length && line.charAt(start) <= ' ') start += 1;
        if (!line.startsWith(TAG_MEDIA_DURATION, start)) return -1;
        start += TAG_MEDIA_DURATION.length();
        if (start >= length || line.charAt(start) != ':') return -1;
        start += 1;
        while (start < length && line.charAt(start) <= ' ') start += 1;
        return start < length ? start : -1;
    }

    private static int getExtInfValueEnd(String line, int start) {
        int end = line.indexOf(',', start);
        if (end < 0) end = line.length();
        while (end > start && line.charAt(end - 1) <= ' ') end -= 1;
        return end;
    }

    private static int getAdSegmentLimit(String m3u8Content) {
        BigDecimal totalDuration = BigDecimal.ZERO;
        for (String raw : m3u8Content.split("\\n")) totalDuration = totalDuration.add(parseExtInfDuration(raw));
        double totalMinutes = totalDuration.doubleValue() / 60;
        if (totalMinutes <= 30) return 18;
        if (totalMinutes <= 60) return 24;
        if (totalMinutes <= 90) return 30;
        return 36;
    }

    // ===================== 以下为 v2 新增 =====================

    // 新增（规则D）参数
    private static final int ISOLATED_MAX_SEGMENTS = 10;
    private static final double ISOLATED_MAX_SECONDS = 90;
    private static final double ISOLATED_OTHER_MIN_SECONDS = 30;

    /**
     * 新增（规则D）：孤立短块＋佐证。
     * 结构条件：中间的 DISCONTINUITY 块 ≤10 片、总时长 <90 秒；除候选块外的其余块都 ≥30 秒且至少 2 块。
     * 佐证（至少一条）：帧率小数与正片不同 / 小数位数与正片不同 / 分片地址在列表中重复 / 块内时长均匀而正片不均匀 / 命名形状与正片不同。
     * 其余块有短于 30 秒的（DIS 噪声很多的列表）直接放弃，宁漏勿误。
     */
    private static String cleanIsolatedShortGroups(String m3u8Content) {
        List<Group> groups = buildDiscontinuityGroups(m3u8Content.split("\n"));
        if (groups.size() < 3) return m3u8Content;
        int first = -1, last = -1, totalSegments = 0;
        for (int i = 0; i < groups.size(); i++) {
            if (groups.get(i).segmentCount == 0) continue;
            if (first < 0) first = i;
            last = i;
            totalSegments += groups.get(i).segmentCount;
        }
        if (first < 0 || first == last) return m3u8Content;
        boolean[] candidate = new boolean[groups.size()];
        int candidates = 0;
        for (int i = first + 1; i < last; i++) {
            Group g = groups.get(i);
            if (g.segmentCount == 0 || g.segmentCount > ISOLATED_MAX_SEGMENTS) continue;
            if (g.totalDuration <= 0 || g.totalDuration >= ISOLATED_MAX_SECONDS) continue;
            candidate[i] = true;
            candidates++;
        }
        if (candidates == 0) return m3u8Content;
        int others = 0;
        for (int i = 0; i < groups.size(); i++) {
            Group g = groups.get(i);
            if (candidate[i] || g.segmentCount == 0) continue;
            // 末尾块可能是正片最后一小段，不要求 ≥30 秒
            if (i != last && g.totalDuration < ISOLATED_OTHER_MIN_SECONDS) {
                LOG.i("echo-fixAdM3u8 isolated rule skipped: noisy discontinuity list");
                return m3u8Content;
            }
            others++;
        }
        if (others < 2) return m3u8Content;
        Group main = findMainGroup(groups);
        if (main == null) return m3u8Content;
        Map<String, Integer> uriCounts = countMediaUris(m3u8Content);
        int masterFrameRate = findDominantFrameRate(groups);
        int majorPrecision = findMajorPrecision(groups);
        boolean mainUniform = isUniform(durationsOf(main), true);
        boolean[] drop = new boolean[groups.size()];
        int removable = 0;
        for (int i = 0; i < groups.size(); i++) {
            if (!candidate[i]) continue;
            Group g = groups.get(i);
            String evidence = isolatedEvidence(g, main, uriCounts, masterFrameRate, majorPrecision, mainUniform);
            if (evidence == null) {
                LOG.i("echo-fixAdM3u8 isolated group #" + i + " has no evidence, keep");
                continue;
            }
            drop[i] = true;
            g.reason = "isolated+" + evidence;
            removable += g.segmentCount;
        }
        if (removable == 0) return m3u8Content;
        if (removable > getAdSegmentLimit(m3u8Content) || removable > totalSegments * 0.3) {
            LOG.i("echo-fixAdM3u8 isolated rule suspicious: " + removable + "/" + totalSegments + ", skip");
            return m3u8Content;
        }
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < groups.size(); i++) {
            if (drop[i]) {
                currentAdCount += groups.get(i).segmentCount;
                groups.get(i).appendPreservedTo(sb);
                LOG.i("echo-fixAdM3u8 drop group #" + i + " (" + groups.get(i).reason + "), segs=" + groups.get(i).segmentCount);
            } else {
                groups.get(i).appendTo(sb);
            }
        }
        return normalizeMediaPlaylist(sb.toString());
    }

    // 新增（规则D）：返回命中的佐证名称，没有则返回 null
    private static String isolatedEvidence(Group g, Group main, Map<String, Integer> uriCounts, int masterFrameRate, int majorPrecision, boolean mainUniform) {
        if (masterFrameRate != 0) {
            FrameRateStats fr = getFrameRateStats(g, masterFrameRate);
            if (fr.mismatched > 0 && fr.mismatched >= fr.matched) return "frame-rate";
        }
        if (majorPrecision >= 0) {
            DecimalPrecisionStats dp = getDecimalPrecisionStats(g, majorPrecision);
            if (dp.total > 0 && dp.mismatched == dp.total) return "precision";
        }
        for (String raw : g.lines) {
            String t = raw.trim();
            if (!isMediaUriLine(t)) continue;
            Integer c = uriCounts.get(stripQuery(t));
            if (c != null && c > 1) return "duplicate-uri";
        }
        if (g.segmentCount >= 3 && !mainUniform && isUniform(durationsOf(g), false)) return "uniform";
        if (main.fileShape.length() > 0 && g.fileShape.length() > 0 && !main.fileShape.equals(g.fileShape)) return "name-shape";
        return null;
    }

    // 新增：小数位数众数（占比 ≥70% 才算），否则返回 -1
    private static int findMajorPrecision(List<Group> groups) {
        Map<Integer, Integer> counts = new HashMap<>();
        int total = 0;
        for (Group group : groups) {
            for (String raw : group.lines) {
                int p = getDecimalPrecision(raw);
                if (p < 0) continue;
                total++;
                Integer c = counts.get(p);
                counts.put(p, c == null ? 1 : c + 1);
            }
        }
        if (total < 8) return -1;
        for (Map.Entry<Integer, Integer> e : counts.entrySet()) {
            if (e.getValue() * 1.0 / total >= 0.7) return e.getKey();
        }
        return -1;
    }

    // 新增：组内各分片时长
    private static List<Double> durationsOf(Group group) {
        List<Double> list = new ArrayList<>();
        for (String raw : group.lines) {
            if (getExtInfValueStart(raw) >= 0) list.add(parseExtInfDuration(raw).doubleValue());
        }
        return list;
    }

    // 新增：时长是否均匀。正片判定时忽略最后一片，并允许 80% 一致；广告块要求全部一致（误差 0.05 秒）
    private static boolean isUniform(List<Double> list, boolean loose) {
        if (loose && list.size() > 1) list = list.subList(0, list.size() - 1);
        if (list.size() < 3) return loose;
        if (!loose) {
            double min = Double.MAX_VALUE, max = -Double.MAX_VALUE;
            for (double d : list) { min = Math.min(min, d); max = Math.max(max, d); }
            return max - min <= 0.05;
        }
        Map<Long, Integer> counts = new HashMap<>();
        int best = 0;
        for (double d : list) {
            long key = Math.round(d * 20); // 0.05 秒一档
            Integer c = counts.get(key);
            c = c == null ? 1 : c + 1;
            counts.put(key, c);
            best = Math.max(best, c);
        }
        return best * 1.0 / list.size() >= 0.8;
    }

    // 新增：统计每个分片地址（去掉查询参数）出现的次数
    private static Map<String, Integer> countMediaUris(String m3u8Content) {
        Map<String, Integer> counts = new HashMap<>();
        for (String raw : m3u8Content.split("\n")) {
            String t = raw.trim();
            if (!isMediaUriLine(t)) continue;
            String key = stripQuery(t);
            Integer c = counts.get(key);
            counts.put(key, c == null ? 1 : c + 1);
        }
        return counts;
    }

    /**
     * 新增（规则E）：密钥三明治。KEY:METHOD=NONE 的区段夹在前后两段真密钥区段之间，且 ≤90 秒，
     * 说明是往加密正片里插入的不加密广告。删除区段分片，接缝处补一个 DISCONTINUITY。
     */
    private static String cleanKeySandwich(String m3u8Content) {
        String[] lines = m3u8Content.split("\n");
        List<Integer> keyIdx = new ArrayList<>();
        int totalSegments = 0;
        for (int i = 0; i < lines.length; i++) {
            String t = lines[i].trim();
            if (t.startsWith(TAG_KEY)) keyIdx.add(i);
            else if (isMediaUriLine(t)) totalSegments++;
        }
        if (keyIdx.size() < 3 || totalSegments == 0) return m3u8Content;
        boolean[] drop = new boolean[lines.length];
        boolean[] seam = new boolean[lines.length];
        int removed = 0;
        for (int k = 1; k < keyIdx.size() - 1; k++) {
            int a = keyIdx.get(k), b = keyIdx.get(k + 1);
            if (!isKeyNone(lines[a]) || isKeyNone(lines[keyIdx.get(k - 1)]) || isKeyNone(lines[b])) continue;
            int segs = 0;
            double seconds = 0;
            for (int i = a + 1; i < b; i++) {
                String t = lines[i].trim();
                if (getExtInfValueStart(t) >= 0) seconds += parseExtInfDuration(t).doubleValue();
                else if (isMediaUriLine(t)) segs++;
            }
            if (segs == 0 || seconds > ISOLATED_MAX_SECONDS || (seconds <= 0 && segs > MAX_AD_GROUP_SEGMENTS_NO_DURATION)) continue;
            for (int i = a; i < b; i++) if (!isGlobalTag(lines[i].trim())) drop[i] = true;
            seam[a] = true;
            removed += segs;
            LOG.i("echo-fixAdM3u8 key sandwich removed: " + segs + " segs, " + (int) seconds + "s");
        }
        if (removed == 0) return m3u8Content;
        if (removed > totalSegments * 0.3) {
            LOG.i("echo-fixAdM3u8 key sandwich suspicious: " + removed + "/" + totalSegments + ", skip");
            return m3u8Content;
        }
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < lines.length; i++) {
            if (seam[i]) sb.append(TAG_DISCONTINUITY).append("\n");
            if (!drop[i]) sb.append(lines[i]).append("\n");
        }
        currentAdCount += removed;
        return normalizeMediaPlaylist(sb.toString());
    }

    private static boolean isKeyNone(String line) {
        return line.toUpperCase().contains("METHOD=NONE");
    }

    /**
     * 新增（规则F）：假分片。EXTINF 小于 0.1 秒且地址在列表中重复出现的分片直接删除。
     */
    private static String cleanDummySegments(String m3u8Content) {
        Map<String, Integer> counts = countMediaUris(m3u8Content);
        StringBuilder sb = new StringBuilder();
        List<String> pending = new ArrayList<>();
        double duration = -1;
        int removed = 0;
        for (String raw : m3u8Content.split("\n")) {
            String t = raw.trim();
            if (t.length() == 0) {
                if (pending.isEmpty()) sb.append(raw).append("\n");
                else pending.add(raw);
                continue;
            }
            if (t.startsWith("#")) {
                if (isSegmentTag(t)) {
                    pending.add(raw);
                    if (getExtInfValueStart(t) >= 0) duration = parseExtInfDuration(t).doubleValue();
                } else {
                    flush(sb, pending);
                    sb.append(raw).append("\n");
                }
                continue;
            }
            Integer c = counts.get(stripQuery(t));
            if (duration >= 0 && duration < 0.1 && c != null && c > 1) {
                keepDiscontinuityOnly(sb, pending, "\n");
                removed++;
            } else {
                flush(sb, pending);
                sb.append(raw).append("\n");
            }
            duration = -1;
        }
        flush(sb, pending);
        if (removed == 0) return m3u8Content;
        currentAdCount += removed;
        LOG.i("echo-fixAdM3u8 dummy segments removed: " + removed);
        return normalizeMediaPlaylist(sb.toString());
    }

    // ===================== v2 新增结束 =====================

    private static class FrameRateStats {
        private int matched;
        private int mismatched;
    }

    private static class DecimalPrecisionStats {
        private int total;
        private int mismatched;
    }

    private static String resolveContent(String tsUrlPre, String m3u8Content) {
        m3u8Content = m3u8Content.replaceAll("\r\n", "\n");
        StringBuilder sb = new StringBuilder();
        for (String line : m3u8Content.split("\n")) {
            sb.append(shouldResolve(line) ? resolve(tsUrlPre, line.trim()) : line).append("\n");
        }
        return sb.toString();
    }

    /**
     * 修改：合并所有命中域名的广告规则。
     * 原逻辑命中第一个域名就 break：当多个规则域名同时命中同一地址（如 "lz" 与 "vip.lz"、"ffzy" 与 "cdn.ffzy"），
     * 只会用到其中一个域名的规则；且 HashMap 遍历顺序不固定，表现为“时灵时不灵”。
     * 匹配方式：保留原来的整串包含匹配（兼容代理地址里带原始地址），并增加按主机名正则匹配（兼容 OK影视 规则写法）。
     */
    private static List<String> getRegex(String tsUrlPre) {
        List<String> list = new ArrayList<>();
        if (tsUrlPre == null || tsUrlPre.length() == 0) return list;
        HashMap<String, ArrayList<String>> hostsRegex = VideoParseRuler.getHostsRegex();
        if (hostsRegex == null || hostsRegex.isEmpty()) return list;
        String decoded = tsUrlPre;
        try {
            decoded = java.net.URLDecoder.decode(tsUrlPre, "UTF-8");
        } catch (Exception ignored) {
        }
        String host = hostOf(decoded).toLowerCase();
        List<String> matchedHosts = new ArrayList<>();
        for (Map.Entry<String, ArrayList<String>> entry : hostsRegex.entrySet()) {
            String rule = entry.getKey();
            ArrayList<String> regex = entry.getValue();
            if (rule == null || rule.length() == 0 || regex == null || regex.isEmpty()) continue;
            if (!hostMatches(tsUrlPre, decoded, host, rule)) continue;
            matchedHosts.add(rule);
            for (String r : regex) if (!list.contains(r)) list.add(r);
        }
        if (!list.isEmpty()) LOG.i("echo-fixAdM3u8 matched rule hosts: " + matchedHosts + ", regex count: " + list.size());
        return list;
    }

    // 新增：规则域名匹配——整串包含（原逻辑）或主机名正则完全匹配
    private static boolean hostMatches(String rawUrl, String decodedUrl, String host, String rule) {
        if (rawUrl.contains(rule) || decodedUrl.contains(rule)) return true;
        if (host.length() == 0) return false;
        try {
            return host.matches(rule);
        } catch (Exception ignored) {
            return false;
        }
    }

    private static String clean(String line, List<String> ads) {
        boolean scan = false;
        for (String ad : ads) {
            if (ad.contains(TAG_DISCONTINUITY) || ad.contains(TAG_MEDIA_DURATION)) {
                // 修复：单条规则正则写错时跳过，不让整个去广告流程异常
                try {
                    line = scanAd(line, ad);
                } catch (Throwable th) {
                    LOG.e("echo-fixAdM3u8 bad rule regex: " + ad + ", " + th.getMessage());
                }
            }
            else if (isDouble(ad)) scan = true;
        }
        return scan ? scan(line, ads) : line;
    }

    /**
     * 新增：CUE-OUT 广告区间的缓存，用于按时长精确删除，或在标签误用时整体回滚。
     */
    private static class CueBreak {
        private final List<String> lines = new ArrayList<>();      // 区间内所有原始行（回滚用）
        private final List<String> keepTags = new ArrayList<>();   // 区间内必须保留的 KEY/MAP/DISCONTINUITY
        private double expected;   // CUE-OUT 声明的广告时长，<=0 表示未知
        private double duration;   // 已累计的广告时长
        private double lastExtInf; // 最近一个 EXTINF 时长
        private int segments;      // 区间内分片数
    }

    // 修改：重写 CUE 处理逻辑，修复孤立 CUE-IN 误删、未闭合 CUE-OUT 删到结尾、DATERANGE 计数错误等问题
    private static String cleanCommonAdMarkers(String line) {
        StringBuilder sb = new StringBuilder();
        List<String> pending = new ArrayList<>();
        CueBreak cue = null;
        boolean changed = false;

        for (String raw : line.split("\n", -1)) {
            String item = raw.trim();
            if (item.length() == 0) {
                if (cue != null) cue.lines.add(raw);
                else if (pending.isEmpty()) sb.append(raw).append("\n");
                else pending.add(raw);
                continue;
            }
            if (item.startsWith("#")) {
                if (item.startsWith(TAG_CUE_IN)) {
                    if (cue != null) {
                        commitCueBreak(sb, cue);
                        cue = null;
                    } else {
                        // 修复：孤立的 CUE-IN 只丢弃标签本身和挂起的广告信号标签，不再删除下一片正片
                        removeAdSignalTags(pending);
                    }
                    changed = true;
                    continue;
                }
                if (isAdBreakStart(item)) {
                    if (cue != null) { // CUE-OUT-CONT 等区间内续标
                        cue.lines.add(raw);
                        continue;
                    }
                    flush(sb, pending);
                    cue = new CueBreak();
                    cue.expected = parseCueExpected(item);
                    cue.lines.add(raw);
                    changed = true;
                    continue;
                }
                if (item.startsWith(TAG_ENDLIST) && cue != null) {
                    // 新增：文件结束时区间仍未闭合，按规则提交或回滚
                    changed |= finishOpenCueBreak(sb, cue);
                    cue = null;
                    sb.append(raw).append("\n");
                    continue;
                }
                if (cue != null) {
                    cue.lines.add(raw);
                    // 新增：区间内的 KEY/MAP/DISCONTINUITY 会影响后续正片，必须保留
                    if (hasUriAttribute(item) || isDiscontinuityTag(item)) cue.keepTags.add(raw);
                    if (getExtInfValueStart(item) >= 0) cue.lastExtInf = parseExtInfDuration(item).doubleValue();
                    continue;
                }
                if (isStandaloneAdTag(item)) {
                    // 修复：DATERANGE 只是标签，不是分片，不再计入 currentAdCount
                    flush(sb, pending);
                    changed = true;
                    continue;
                }
                if (isSegmentTag(item) || isAdSignalTag(item)) {
                    pending.add(raw);
                } else {
                    flush(sb, pending);
                    sb.append(raw).append("\n");
                }
                continue;
            }

            if (cue != null) {
                cue.lines.add(raw);
                cue.segments += 1;
                cue.duration += cue.lastExtInf;
                cue.lastExtInf = 0;
                if (cue.expected > 0 && cue.duration >= cue.expected - 0.5) {
                    // 新增：达到 CUE-OUT 声明的时长即结束广告区间
                    commitCueBreak(sb, cue);
                    cue = null;
                } else if (cue.expected <= 0 && cue.duration > MAX_CUE_BREAK_SECONDS) {
                    // 新增：未声明时长且过长，视为标签误用，回滚
                    rollbackCueBreak(sb, cue);
                    cue = null;
                }
                continue;
            }

            // 修改：广告 URL 判定只看路径和主机名，忽略查询参数
            if (hasAdSignal(pending) || isAdUrl(item)) {
                // 修改：保留 DISCONTINUITY，避免删除后时间戳跳变
                keepDiscontinuityOnly(sb, pending, "\n");
                currentAdCount += 1;
                changed = true;
                continue;
            }
            flush(sb, pending);
            sb.append(raw).append("\n");
        }

        if (cue != null) changed |= finishOpenCueBreak(sb, cue);
        flush(sb, pending);
        return changed ? normalizeMediaPlaylist(sb.toString()) : line;
    }

    // 新增：解析 CUE-OUT / CUE-OUT-CONT 声明的剩余广告时长
    private static double parseCueExpected(String item) {
        Matcher d = REGEX_CUE_DURATION.matcher(item);
        if (!d.find()) return 0;
        try {
            double total = Double.parseDouble(d.group(1));
            Matcher e = REGEX_CUE_ELAPSED.matcher(item);
            if (e.find()) total -= Double.parseDouble(e.group(1));
            return Math.max(total, 0);
        } catch (Exception ignored) {
            return 0;
        }
    }

    // 新增：确认广告区间，删除其中分片，仅保留 KEY/MAP/DISCONTINUITY
    private static void commitCueBreak(StringBuilder sb, CueBreak cue) {
        currentAdCount += cue.segments;
        for (String tag : cue.keepTags) sb.append(tag).append("\n");
        if (cue.segments > 0) sb.append(TAG_DISCONTINUITY).append("\n");
        LOG.i("echo-fixAdM3u8 cue break removed: " + cue.segments + " segs, " + (int) cue.duration + "s");
    }

    // 新增：回滚广告区间，原样输出（去掉 CUE 标签）
    private static void rollbackCueBreak(StringBuilder sb, CueBreak cue) {
        for (String raw : cue.lines) {
            if (isAdBreakStart(raw.trim())) continue;
            sb.append(raw).append("\n");
        }
        LOG.i("echo-fixAdM3u8 cue break rollback: no duration and too long (" + (int) cue.duration + "s)");
    }

    // 新增：文件结束仍未闭合的区间——有声明时长或较短则删除，否则回滚
    private static boolean finishOpenCueBreak(StringBuilder sb, CueBreak cue) {
        if (cue.expected > 0 || cue.duration <= MAX_CUE_BREAK_SECONDS) {
            commitCueBreak(sb, cue);
            return true;
        }
        rollbackCueBreak(sb, cue);
        return true;
    }

    // 新增：从挂起标签中去掉广告信号标签
    private static void removeAdSignalTags(List<String> pending) {
        for (int i = pending.size() - 1; i >= 0; i--) {
            String t = pending.get(i).trim();
            if (isAdBreakStart(t) || isAdSignalTag(t)) pending.remove(i);
        }
    }

    // 新增：删除分片时，只把挂起标签中的 DISCONTINUITY 写出，其余（EXTINF 等）丢弃
    private static void keepDiscontinuityOnly(StringBuilder sb, List<String> pending, String linesplit) {
        for (String line : pending) {
            if (isDiscontinuityTag(line.trim())) appendLine(sb, line, linesplit);
        }
        pending.clear();
    }

    private static void flush(StringBuilder sb, List<String> pending) {
        for (String line : pending) sb.append(line).append("\n");
        pending.clear();
    }

    private static void flush(StringBuilder sb, List<String> pending, String linesplit) {
        for (String line : pending) appendLine(sb, line, linesplit);
        pending.clear();
    }

    private static void appendLine(StringBuilder sb, String line, String linesplit) {
        sb.append(line).append(linesplit);
    }

    private static boolean hasAdSignal(List<String> pending) {
        for (String line : pending) {
            if (isAdBreakStart(line.trim()) || isAdSignalTag(line.trim())) return true;
        }
        return false;
    }

    private static boolean isAdBreakStart(String line) {
        return line.startsWith(TAG_CUE_OUT);
    }

    private static boolean isAdSignalTag(String line) {
        // 增强：支持更多广告信号标记
        if (line.startsWith("#EXT-OATCLS-SCTE35")) return true;
        if (line.startsWith("#EXT-X-SCTE35")) return true;
        if (line.startsWith("#EXT-X-SPLICEPOINT-SCTE35")) return true;
        if (line.startsWith(TAG_CUE_IN)) return false; // 修复：CUE-IN 是广告结束标记，不是广告信号
        if (line.startsWith("#EXT-X-CUE")) return true; // 新增
        if (line.startsWith("#EXT-X-ASSET")) return true;
        if (line.startsWith("#EXT-X-VMAP-AD-BREAK")) return true;
        if (line.startsWith("#EXT-X-AD")) return true; // 新增
        if (line.startsWith("#EXT-X-DISCONTINUITY-SEQUENCE")) return false; // 排除正常标记
        return false;
    }

    private static boolean isSegmentTag(String line) {
        if (line.startsWith("#EXT-X-DISCONTINUITY-SEQUENCE")) return false;
        return line.startsWith(TAG_MEDIA_DURATION) || line.startsWith("#EXT-X-BYTERANGE") || line.startsWith("#EXT-X-PROGRAM-DATE-TIME") || line.startsWith("#EXT-X-DISCONTINUITY") || line.startsWith("#EXT-X-PART") || line.startsWith("#EXT-X-PRELOAD-HINT");
    }

    private static boolean isStandaloneAdTag(String line) {
        if (!line.startsWith(TAG_DATERANGE)) return false;
        return isAdLikeText(line) || line.contains("X-ASSET-URI") || line.contains("X-ASSET-LIST");
    }

    private static boolean isAdLikeText(String line) {
        String lower = line.toLowerCase();
        return lower.contains("scte") || lower.contains("cue") || lower.contains("interstitial") ||
               lower.contains("vmap") || lower.contains("vast") || lower.contains("advert") ||
               lower.contains("commercial") || lower.contains("ad-") || lower.contains("ad_") ||
               lower.contains("ad.") || lower.contains("preroll") || lower.contains("midroll") ||
               lower.contains("postroll") || lower.contains("bumper"); // 增强
    }

    private static boolean isAdSegmentUri(String line) {
        return REGEX_AD_SEGMENT_URI.matcher(line).find();
    }

    // 增强：检查是否包含广告域名特征
    private static boolean hasAdDomain(String url) {
        String lower = url.toLowerCase();
        for (String keyword : AD_DOMAIN_KEYWORDS) {
            if (lower.contains(keyword)) {
                return true;
            }
        }
        return false;
    }

    // 新增：广告 URL 统一判定——关键词只匹配去掉查询参数后的地址，广告域名只匹配主机名
    private static boolean isAdUrl(String url) {
        String clean = stripQuery(url);
        String host = hostOf(clean);
        return isAdSegmentUri(clean) || hasAdDomain(host.length() > 0 ? host : clean);
    }

    // 修改：支持 2 组（片头广告 + 正片），并增加序号断档、片头广告、时长上限判定
    private static String cleanDiscontinuityGroups(String m3u8Content) {
        String[] lines = m3u8Content.split("\n");
        List<Group> groups = buildDiscontinuityGroups(lines);
        if (groups.size() < 2) return m3u8Content;
        Group main = findMainGroup(groups);
        if (main == null || main.segmentCount < 3) return m3u8Content;

        boolean[] drop = new boolean[groups.size()];
        int removable = 0, total = 0;
        for (int i = 0; i < groups.size(); i++) {
            total += groups.get(i).segmentCount;
            if (shouldDropGroup(groups, i, main)) {
                drop[i] = true;
                removable += groups.get(i).segmentCount;
            }
        }
        if (removable == 0) return m3u8Content;
        // 新增：本步骤的安全上限
        if (removable > total * 0.3) {
            LOG.i("echo-fixAdM3u8 discontinuity groups suspicious: " + removable + "/" + total + ", skip");
            return m3u8Content;
        }

        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < groups.size(); i++) {
            if (drop[i]) {
                currentAdCount += groups.get(i).segmentCount;
                // 修复：删除组时保留文件头标签和生效的 KEY/MAP
                groups.get(i).appendPreservedTo(sb);
                LOG.i("echo-fixAdM3u8 drop group #" + i + " (" + groups.get(i).reason + "), segs=" + groups.get(i).segmentCount);
                continue;
            }
            groups.get(i).appendTo(sb);
        }
        return normalizeMediaPlaylist(sb.toString());
    }

    private static List<Group> buildDiscontinuityGroups(String[] lines) {
        List<Group> groups = new ArrayList<>();
        Group group = new Group();
        for (String raw : lines) {
            String line = raw.trim();
            if (line.startsWith(TAG_DISCONTINUITY) && group.hasMedia()) {
                groups.add(group);
                group = new Group();
            }
            group.add(raw);
        }
        if (group.hasMedia() || !group.lines.isEmpty()) groups.add(group);
        return groups;
    }

    private static Group findMainGroup(List<Group> groups) {
        Group main = null;
        for (Group group : groups) {
            if (group.segmentCount == 0) continue;
            if (main == null || group.score() > main.score()) main = group;
        }
        return main;
    }

    private static boolean shouldDropGroup(List<Group> groups, int index, Group main) {
        Group group = groups.get(index);
        if (group == main || group.segmentCount == 0) return false;

        // 增强：检查广告域名和URL特征
        boolean hasAdFeature = group.adLikeCount > 0 || hasAdDomain(group.host) ||
                              isAdSegmentUri(group.pathPrefix);

        // 新增：时长上限，非强特征只处理短组，防止换 CDN 的正片长段被误删
        boolean withinCap = group.totalDuration > 0 ? group.totalDuration <= MAX_AD_GROUP_SECONDS
                : group.segmentCount <= MAX_AD_GROUP_SEGMENTS_NO_DURATION;

        // 修改：原条件基础上叠加时长上限（强特征不受限）
        boolean shortGroup = (group.segmentCount <= 2 ||
                           (main.totalDuration > 0 && group.totalDuration > 0 &&
                            group.totalDuration < main.totalDuration * 0.18)) && (hasAdFeature || withinCap);

        boolean differentHost = main.host.length() > 0 && group.host.length() > 0 &&
                               !main.host.equals(group.host);

        boolean differentPath = main.pathPrefix.length() > 0 && group.pathPrefix.length() > 0 &&
                               !main.pathPrefix.equals(group.pathPrefix);

        // 新增：文件命名形状不同（数字归一化后比较，哈希名不比较）
        boolean differentShape = main.fileShape.length() > 0 && group.fileShape.length() > 0 &&
                               !"*".equals(main.fileShape) && !main.fileShape.equals(group.fileShape);

        // 新增：序号断档——前后组序号首尾相接，本组夹在中间
        boolean sequenceBreak = withinCap && isSequenceBreak(groups, index);

        // 新增：片头广告——第一个组，后面正片从 0/1 号开始，且本组目录或命名不同
        boolean preRoll = index == 0 && withinCap && isPreRoll(groups, index, main) && (differentPath || differentShape || differentHost);

        if (groups.size() == 2) {
            // 只有 2 组时只认强特征，避免误删
            boolean drop = (shortGroup && (hasAdFeature || differentHost)) || preRoll;
            if (drop) group.reason = hasAdFeature ? "ad-feature" : (differentHost ? "host" : "pre-roll");
            return drop;
        }

        boolean adLike = hasAdFeature || differentHost || (group.segmentCount <= 2 && differentPath)
                || (differentPath && differentShape) || sequenceBreak;

        boolean drop = (shortGroup && adLike) || preRoll;
        if (drop) {
            group.reason = hasAdFeature ? "ad-feature" : differentHost ? "host" : sequenceBreak ? "sequence-break"
                    : preRoll ? "pre-roll" : "path/shape";
        }
        return drop;
    }

    // 新增：前一个有分片的组的最后序号 + 1 == 后一个组的首序号，则中间这组是插入的
    private static boolean isSequenceBreak(List<Group> groups, int index) {
        Group prev = null, next = null;
        for (int i = index - 1; i >= 0; i--) if (groups.get(i).segmentCount > 0) { prev = groups.get(i); break; }
        for (int i = index + 1; i < groups.size(); i++) if (groups.get(i).segmentCount > 0) { next = groups.get(i); break; }
        if (prev == null || next == null) return false;
        if (prev.lastIndex == null || next.firstIndex == null) return false;
        if (next.firstIndex - prev.lastIndex != 1) return false;
        if (!prev.fileShape.equals(next.fileShape)) return false;
        Group cur = groups.get(index);
        return cur.firstIndex == null || !cur.firstIndex.equals(next.firstIndex);
    }

    // 新增：片头广告判定
    private static boolean isPreRoll(List<Group> groups, int index, Group main) {
        Group next = null;
        for (int i = index + 1; i < groups.size(); i++) if (groups.get(i).segmentCount > 0) { next = groups.get(i); break; }
        if (next == null || next.firstIndex == null) return false;
        if (next.firstIndex > 1) return false;
        if (!next.fileShape.equals(main.fileShape)) return false;
        Group cur = groups.get(index);
        return cur.lastIndex == null || cur.lastIndex + 1 != next.firstIndex;
    }

    private static String hostOf(String url) {
        if (!url.startsWith("http://") && !url.startsWith("https://")) return "";
        int start = url.indexOf("://") + 3;
        int end = url.indexOf('/', start);
        return end > start ? url.substring(start, end) : url.substring(start);
    }

    private static String pathPrefixOf(String url) {
        String clean = url;
        int query = clean.indexOf('?');
        if (query >= 0) clean = clean.substring(0, query);
        int slash = clean.lastIndexOf('/');
        return slash > 0 ? clean.substring(0, slash + 1) : "";
    }

    // 新增：去掉查询参数
    private static String stripQuery(String url) {
        if (url == null) return "";
        int query = url.indexOf('?');
        return query >= 0 ? url.substring(0, query) : url;
    }

    // 新增：去掉开头空白
    private static String trimLeading(String s) {
        int i = 0;
        while (i < s.length() && s.charAt(i) <= ' ') i++;
        return i == 0 ? s : s.substring(i);
    }

    // 新增：文件名（不含扩展名）
    private static String fileBaseNameOf(String url) {
        String clean = stripQuery(url);
        int slash = clean.lastIndexOf('/');
        String name = slash >= 0 ? clean.substring(slash + 1) : clean;
        int dot = name.lastIndexOf('.');
        return dot > 0 ? name.substring(0, dot) : name;
    }

    // 新增：文件命名形状，数字归一化为 #，哈希名统一为 *
    private static String fileShapeOf(String url) {
        String base = fileBaseNameOf(url);
        if (REGEX_HASH_NAME.matcher(base).matches()) return "*";
        return REGEX_DIGITS.matcher(base).replaceAll("#");
    }

    // 新增：文件名最后一段数字作为序号（哈希名不取）
    private static Long fileIndexOf(String url) {
        String base = fileBaseNameOf(url);
        if (REGEX_HASH_NAME.matcher(base).matches()) return null;
        Matcher m = REGEX_LAST_NUMBER.matcher(base);
        if (!m.find()) return null;
        String g = m.group(1);
        if (g.length() > 12) return null;
        try {
            return Long.parseLong(g);
        } catch (Exception ignored) {
            return null;
        }
    }

    private static String toAbsoluteUrl(String base, String url) {
        if (url == null) return "";
        String line = url.trim();
        if (line.length() == 0 || line.startsWith("http://") || line.startsWith("https://")) return line;
        return UriUtil.resolve(base, line);
    }

    private static boolean shouldKeepMediaUrl(String absoluteUrl, boolean domainFiltering, String maxTimesPreUrl, HashMap<String, Integer> preUrlMap) {
        if (!domainFiltering) return absoluteUrl.startsWith(maxTimesPreUrl);
        int ifirst = absoluteUrl.indexOf('/', 9);
        String domain = (ifirst > 0) ? absoluteUrl.substring(0, ifirst) : absoluteUrl;
        Integer cnt = preUrlMap.get(domain);
        return domain.equals(maxTimesPreUrl) || (cnt != null && cnt > timesNoAd);
    }

    private static boolean hasUriAttribute(String line) {
        return line.startsWith(TAG_KEY) || line.startsWith(TAG_MAP);
    }

    private static String resolveUriLine(String base, String line) {
        Matcher matcher = REGEX_URI.matcher(line);
        String value = matcher.find() ? matcher.group(1) : null;
        return value == null ? line : line.replace(value, UriUtil.resolve(base, value));
    }

    private static String normalizeMediaPlaylist(String content) {
        StringBuilder sb = new StringBuilder();
        boolean seenMedia = false;
        boolean hasPendingDiscontinuity = false;
        String pendingDiscontinuity = "";
        for (String raw : content.replaceAll("\r\n", "\n").split("\n", -1)) {
            String item = raw.trim();
            if (isDiscontinuityTag(item)) {
                if (seenMedia && !hasPendingDiscontinuity) {
                    pendingDiscontinuity = raw;
                    hasPendingDiscontinuity = true;
                }
                continue;
            }
            if (hasPendingDiscontinuity) {
                if (item.length() == 0) continue;
                if (!item.startsWith(TAG_ENDLIST)) sb.append(pendingDiscontinuity).append("\n");
                hasPendingDiscontinuity = false;
            }
            if (item.length() == 0 && sb.length() == 0) continue;
            sb.append(raw).append("\n");
            if (isMediaUriLine(item)) seenMedia = true;
        }
        return sb.toString();
    }

    private static boolean isPlayableMediaPlaylist(String content) {
        if (content == null || !content.startsWith("#EXTM3U")) return false;
        int mediaCount = 0;
        boolean pendingExtInf = false;
        for (String raw : content.replaceAll("\r\n", "\n").split("\n")) {
            String line = raw.trim();
            if (line.length() == 0) continue;
            if (line.startsWith(TAG_MEDIA_DURATION)) {
                if (pendingExtInf) return false;
                pendingExtInf = true;
            } else if (isMediaUriLine(line)) {
                mediaCount += 1;
                pendingExtInf = false;
            } else if (line.startsWith(TAG_ENDLIST) && pendingExtInf) {
                return false;
            }
        }
        return mediaCount > 0 && !pendingExtInf;
    }

    private static String keepVodEndList(String original, String result) {
        if (result == null) return null;
        if (!hasEndList(original) || hasEndList(result)) return result;
        return result + (result.endsWith("\n") ? "" : "\n") + TAG_ENDLIST + "\n";
    }

    private static boolean hasEndList(String content) {
        if (content == null) return false;
        for (String raw : content.replaceAll("\r\n", "\n").split("\n")) {
            if (raw.trim().startsWith(TAG_ENDLIST)) return true;
        }
        return false;
    }

    private static boolean isMediaUriLine(String line) {
        return line.length() > 0 && !line.startsWith("#");
    }

    private static boolean isDiscontinuityTag(String line) {
        return line.startsWith(TAG_DISCONTINUITY) && !line.startsWith("#EXT-X-DISCONTINUITY-SEQUENCE");
    }

    // 新增：文件头/全局标签，删除组时也必须保留
    private static boolean isGlobalTag(String line) {
        return line.startsWith("#EXTM3U") || line.startsWith("#EXT-X-VERSION") || line.startsWith("#EXT-X-TARGETDURATION")
                || line.startsWith("#EXT-X-MEDIA-SEQUENCE") || line.startsWith("#EXT-X-PLAYLIST-TYPE")
                || line.startsWith("#EXT-X-INDEPENDENT-SEGMENTS") || line.startsWith("#EXT-X-ALLOW-CACHE")
                || line.startsWith("#EXT-X-START") || line.startsWith("#EXT-X-DISCONTINUITY-SEQUENCE")
                || line.startsWith(TAG_ENDLIST);
    }

    private static class Group {
        private final List<String> lines = new ArrayList<>();
        private int segmentCount = 0;
        private int adLikeCount = 0;
        private double totalDuration = 0;
        private String host = "";
        private String pathPrefix = "";
        // 新增：删除本组时需要保留的行
        private final List<String> globalTags = new ArrayList<>();
        private String lastKey = null;
        private String lastMap = null;
        // 新增：命名形状与序号，用于序号断档/片头广告判定
        private String fileShape = "";
        private Long firstIndex = null;
        private Long lastIndex = null;
        private String reason = "";

        private void add(String raw) {
            lines.add(raw);
            String line = raw.trim();
            int durationStart = getExtInfValueStart(line);
            if (durationStart >= 0) {
                int durationEnd = getExtInfValueEnd(line, durationStart);
                try {
                    totalDuration += Double.parseDouble(line.substring(durationStart, durationEnd));
                } catch (Exception ignored) {
                }
            }
            if (line.length() == 0 || line.startsWith("#")) {
                // 新增：记录全局标签和生效的 KEY/MAP
                if (isGlobalTag(line)) globalTags.add(raw);
                else if (line.startsWith(TAG_KEY)) lastKey = raw;
                else if (line.startsWith(TAG_MAP)) lastMap = raw;
                if (isAdSignalTag(line) || isStandaloneAdTag(line)) adLikeCount += 1;
                return;
            }
            segmentCount += 1;
            if (isAdUrl(line)) adLikeCount += 1; // 修改：忽略查询参数
            if (host.length() == 0) host = hostOf(line);
            if (pathPrefix.length() == 0) pathPrefix = pathPrefixOf(line);
            // 新增：命名形状取首个分片，序号记录首尾
            if (fileShape.length() == 0) fileShape = fileShapeOf(line);
            Long idx = fileIndexOf(line);
            if (idx != null) {
                if (firstIndex == null) firstIndex = idx;
                lastIndex = idx;
            }
        }

        private boolean hasMedia() {
            return segmentCount > 0;
        }

        private void appendTo(StringBuilder sb) {
            for (String line : lines) sb.append(line).append("\n");
        }

        // 新增：本组被删除时，仍输出全局标签和组结束时生效的 KEY/MAP，保证后续分片解密与解析正确
        private void appendPreservedTo(StringBuilder sb) {
            for (String line : globalTags) sb.append(line).append("\n");
            if (lastKey != null) sb.append(lastKey).append("\n");
            if (lastMap != null) sb.append(lastMap).append("\n");
        }

        private double score() {
            return totalDuration > 0 ? totalDuration : segmentCount;
        }
    }

    private static String scanAd(String line,String TAG_AD) {
        Matcher m1 = getPattern(TAG_AD).matcher(line);
        List<String> needRemoveAd = new ArrayList<>();
        while (m1.find()) {
            String group = m1.group();
            String groupCleaned = group.replace(TAG_ENDLIST, "");
            Matcher m2 = REGEX_MEDIA_DURATION.matcher(group);
            int tCount = 0;
            while (m2.find()) {
                tCount+=1;
            }
            needRemoveAd.add(groupCleaned);
            currentAdCount+=tCount;
        }
        for (String rem : needRemoveAd) {
            line = line.replace(rem, "");
        }
        return line;
    }

    private static String scan(String line, List<String> ads) {
        Matcher m1 = REGEX_X_DISCONTINUITY.matcher(line);
        List<String> needRemoveAd = new ArrayList<>();
        while (m1.find()) {
            String group = m1.group();
            String groupCleaned = group.replace(TAG_ENDLIST, "");
            Matcher m2 = REGEX_MEDIA_DURATION.matcher(group);
            BigDecimal ft = BigDecimal.ZERO,lt = BigDecimal.ZERO,t = BigDecimal.ZERO;
            int tCount = 0;
            while (m2.find()) {
                if (ft.equals(BigDecimal.ZERO))ft = new BigDecimal(m2.group(1));
                lt = new BigDecimal(m2.group(1));
                t = t.add(lt);
                tCount+=1;
            }

            String ftStr = ft.toString(),ltStr = lt.toString(),tStr = t.toString();
            for (String ad : ads) {
                if (ad.startsWith("-")) {
                    String adClean = ad.substring(1);
                    // Match the last segment duration.
                    if (ltStr.startsWith(adClean)) {
                        needRemoveAd.add(groupCleaned);
                        currentAdCount+=tCount;
                        break;
                    }
                } else {
                    // Match the first segment duration or total ad duration.
                    if (ftStr.startsWith(ad) || tStr.startsWith(ad)) {
                        needRemoveAd.add(groupCleaned);
                        currentAdCount+=tCount;
                        break;
                    }
                }
            }
        }
        for (String rem : needRemoveAd) {
            line = line.replace(rem, "");
        }
        return line;
    }

    private static boolean isDouble(String ad) {
        try {
            return Double.parseDouble(ad) != 0;
        } catch (Exception e) {
            return false;
        }
    }

    private static boolean shouldResolve(String line) {
        String item = line.trim();
        if (item.length() == 0) return false;
        return (!item.startsWith("#") && !item.startsWith("http")) || hasUriAttribute(item);
    }

    private static String resolve(String base, String line) {
        if (hasUriAttribute(line)) {
            return resolveUriLine(base, line);
        } else {
            return UriUtil.resolve(base, line);
        }
    }
}
'''


def main():
    path = find_target()
    text, newline, bom = read_text(path)
    if MARKER in text:
        print("[跳过] %s：已打过补丁" % PATCH_NAME)
        return
    if "public class M3u8" not in text or "public static String purify(" not in text:
        fail("文件内容与预期不符（没有找到 M3u8 类或 purify 方法）")
    write_text(path, NEW_CONTENT, newline, bom)
    print("[完成] %s -> %s" % (PATCH_NAME, path))


if __name__ == "__main__":
    main()
