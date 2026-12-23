# 中文备注：仅移除首页资源站名称的清缓存点击操作，不修改焦点、左右键、长按及其他功能。
from pathlib import Path

path = Path('app/src/main/java/com/github/tvbox/osc/ui/activity/HomeActivity.java')
text = path.read_text(encoding='utf-8')
start = '        tvName.setOnClickListener(new View.OnClickListener() {'
end = '        tvName.setOnLongClickListener(new View.OnLongClickListener() {'
if text.count(start) != 1 or text.count(end) != 1:
    raise SystemExit('无法唯一定位标题点击事件，停止补丁，避免误改。')
i = text.index(start)
j = text.index(end)
if i >= j:
    raise SystemExit('标题事件顺序异常，停止补丁。')
# 中文备注：点击标题只显示已有的资源站列表，不再清除 Spider/JAR 缓存或刷新首页。
replacement = '''        tvName.setOnClickListener(new View.OnClickListener() {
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
text = text[:i] + replacement + text[j:]
if 'switchHomeSourceByDirection(' not in text:
    raise SystemExit('未找到左右切源补丁，停止修改。')
path.write_text(text, encoding='utf-8')
print('已移除标题清缓存点击操作，保留左右切源与长按设置。')
