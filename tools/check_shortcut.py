"""检查生成的快捷指令：判断/循环是否成对闭合，有没有用到从没赋值的变量。"""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__) + "/..")
import build_shortcut as b

def refs(o, out):
    if isinstance(o, dict):
        if o.get("Type") == "Variable" and "VariableName" in o:
            out.add(o["VariableName"])
        for v in o.values():
            refs(v, out)
    elif isinstance(o, list):
        for v in o:
            refs(v, out)

for mode in ("share", "mock"):
    s = b.build(mode)
    stack, ok, setv, used = [], True, set(), set()
    for i, a in enumerate(s.actions):
        p = a["WFWorkflowActionParameters"]
        if "GroupingIdentifier" in p:
            m, gid = p.get("WFControlFlowMode"), p["GroupingIdentifier"]
            if m == 0:
                stack.append(gid)
            elif m == 1:
                ok &= bool(stack) and stack[-1] == gid
            elif m == 2:
                ok &= bool(stack) and stack.pop() == gid
        if a["WFWorkflowActionIdentifier"].endswith(("setvariable", "appendvariable")):
            setv.add(p["WFVariableName"])
        refs(p, used)
    undefined = used - setv - {"Repeat Item", "Repeat Index"}
    print(f"[{mode}] 动作 {len(s.actions)} 个 | 结构闭合：{'✅' if ok and not stack else '❌'} | 未赋值就使用的变量：{sorted(undefined) or '无'}")
