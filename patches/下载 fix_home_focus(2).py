# 中文备注：最小修复：分类栏按上键时允许进入顶部资源站名称，不再被原有刷新操作截获。
from pathlib import Path
p = Path('app/src/main/java/com/github/tvbox/osc/ui/activity/HomeActivity.java')
s = p.read_text(encoding='utf-8')
needle = '''                if (direction == View.FOCUS_UP) {
                    BaseLazyFragment baseLazyFragment = fragments.get(sortFocused);'''
replacement = '''                if (direction == View.FOCUS_UP) {
                    // 中文备注：首页顶部可见时，上键优先将焦点移到资源站名称，避免触发分类刷新。
                    if (topHide == 0 && tvName != null && tvName.isShown() && tvName.isFocusable()) {
                        tvName.requestFocus();
                        return true;
                    }
                    BaseLazyFragment baseLazyFragment = fragments.get(sortFocused);'''
if s.count(needle) != 1:
    raise SystemExit('上键边界处理位置已变化，停止修改')
if 'switchHomeSourceByDirection(' not in s:
    raise SystemExit('左右切源补丁未应用，停止修改')
s = s.replace(needle, replacement, 1)
p.write_text(s, encoding='utf-8')
print('已修复分类栏上键进入资源站名称的导航路径')
