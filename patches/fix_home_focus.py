# 中文备注：在 GitHub Actions 拉取并应用原补丁后，修复标题焦点触发缓存清理和焦点被分类栏抢走的问题。
from pathlib import Path
import re

p = Path('app/src/main/java/com/github/tvbox/osc/ui/activity/HomeActivity.java')
s = p.read_text(encoding='utf-8')

# 1. 原来标题点击会删除 Spider/JAR 缓存；改成打开已有资源站选择弹窗。
start = '        tvName.setOnClickListener(new View.OnClickListener() {'
end = '        tvName.setOnLongClickListener(new View.OnLongClickListener() {'
if s.count(start) != 1 or s.count(end) != 1:
    raise SystemExit('HomeActivity title click listener changed; aborting safely')
a, b = s.index(start), s.index(end)
replacement = '''        // 修复：标题点击/确认仅弹出资源站列表，不再触发缓存清理或重启首页。
        tvName.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                if (dataInitOk && jarInitOk) {
                    showSiteSwitch();
                } else {
                    jumpActivity(SettingActivity.class);
                }
            }
        });
'''
s = s[:a] + replacement + s[b:]

# 2. RecyclerView 刷新后会强制 requestFocus 到第一个分类，标题有焦点时禁止抢焦点。
needle = '                    if (firstChild != null) {\n                        mGridView.setSelectedPosition(0);\n                        firstChild.requestFocus();'
if s.count(needle) != 1:
    raise SystemExit('Category focus callback changed; aborting safely')
s = s.replace(needle, '''                    // 修复：正在用左右键切源时，不允许分类栏抢走标题焦点。
                    if (firstChild != null && (tvName == null || !tvName.hasFocus())) {
                        mGridView.setSelectedPosition(0);
                        firstChild.requestFocus();''', 1)

# 3. 保持标题左右方向键的已有补丁，不碰播放器或缓存管理的其他入口。
if 'switchHomeSourceByDirection(' not in s:
    raise SystemExit('Original left/right source-switch patch not applied; aborting safely')
p.write_text(s, encoding='utf-8')
print('Home focus hotfix applied')
