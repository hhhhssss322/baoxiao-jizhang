#!/usr/bin/env python3
"""生成“报销记一笔”快捷指令。

python3 build_shortcut.py          # 发给她的版本：导入时填 App ID / Secret / 多维表格链接
python3 build_shortcut.py --local  # 本机测试版：直接带上 config.json 里的凭证（不要外传）
python3 build_shortcut.py --mock   # 对接本地模拟服务器、跳过所有弹窗，用于在 Mac 上自动化测试
python3 build_shortcut.py --mockui # 对接本地模拟服务器、保留弹窗，用于手动点一遍交互
python3 build_shortcut.py --localauto # 用真实凭证、跳过弹窗，自动写入“测试A”（仅本机测试）
"""
import json, os, subprocess, sys
from pathlib import Path
from sclib import *

HERE = Path(__file__).resolve().parent
OUT = HERE / "build"

# 识别规则（tools/parse_test.py 直接引用这些正则，改这里两边同步）
# 正负号后面可跟货币符号；手机识别常把“¥”认成“·”“•”“*”“Y”，也一并接受
SIGN = r'(?:[-−–—一+＋][ \t]*[¥￥·•∙*Y]?|[¥￥])'                                # 如“-¥”“-·”“+”“¥”
NUM = r'\d[\d,，]*[.．]\d{2}'                                                    # 手机识别常把逗号、小数点认成全角
AMT = r'(?:([^\n]*)\n)?[ \t]*(' + SIGN + r')[ \t]*(' + NUM + r')'               # 金额，连同它上面一行
AFTER = SIGN + r'[ \t]*' + NUM + r'[ \t]*\n([^\n]+)'                            # 金额下面一行
GOOD_DESC = r'^(?!.*(?:成功|状态|详情|账单|完成|服务|Back Tap|报销记一笔)).*[^\s•·＞>].*$'  # 像商户名的行
CLEAN_DESC = r'^[\s•·]+|[\s＞>]+$'
GOODS = r'(?:商品说明|商品)\n([^\n]+)'                                          # “商品”一栏写进备注
TIME = r'20\d{2}[-–—年/.]\d{1,2}[-–—月/.]\d{1,2}日?[ \t]*\d{1,2}[:：]\d{2}(?:[:：]\d{2})?'
# ---- 支付平台关键词库：截图里出现这些词就判定是该平台（按顺序判断，先支付宝，再微信，再银行）----
# 发现新的特征词，加到对应列表里，重新生成快捷指令即可
PLATFORM_WORDS = [
    ("支付宝", ["支付宝", "余额宝", "余利宝", "花呗", "借呗", "收款方全称", "创建时间", "账户余额", "账单分类",
               "计入收支", "往来流水证明", "电子回单", "蚂蚁"]),
    ("微信", ["微信", "零钱", "零钱通", "财付通", "商户全称", "收单机构", "小程序", "已存入零钱", "转账说明",
             "群收款", "电子凭证", "朋友圈"]),
    ("银行卡", ["云闪付", "银联", "UnionPay", "手机银行", "储蓄卡", "信用卡", "银行卡", "Debit card", "Credit card"]),
]
PLATFORM_RE = [(name, "|".join(words)) for name, words in PLATFORM_WORDS]
# 识别结果里的干扰行：状态栏时间、“Back Tap / 报销记一笔”横幅、导航按钮等
NOISE = r'(?m)^[ \t]*(?:Back Tap|报销记一笔|\d{1,2}:\d{2}|全部账单|[<>＜＞×✕xX…!！.·•]*)[ \t]*\n'
# 账单页的标签名。截图被识别成“先列完所有标签、再列内容”时，标签下一行还是标签，要丢掉
LABELS = (r'^\s*(?:当前状态|支付时间|商品|商品说明|商户全称|收单机构|支付方式|付款方式|收款方式|交易单号|商户单号|'
          r'转账单号|收款方全称|创建时间|订单号|账单分类|标签|备注|转帐时间|转账时间|收款时间|转账说明|对方账户|'
          r'Transaction|Time|Card Number|Order amount)\s*$')
# 付款方式按内容格式兜底：如“建设银行储蓄卡（1234）”“CCBDebit card[1234]”
PAY_CONTENT = r'[^\n|]{0,10}(?:储蓄卡|信用卡|借记卡)[（(]\d{4}[）)]|[A-Z]{2,6}(?:Debit|Credit) ?card\S*|零钱通|余额宝|账户余额|花呗'
PAY_METHOD = r'(?:支付方式|付款方式|收款方式|付款卡|Card Number)[ \t]*\n?([^\n]+)'                        # 具体扣款来源，写进“付款方式”
OUTFLOW = r'^(?:项目支出|退回公司|调拨转出)$'                                     # 这些类型金额记负数
TYPES = ["项目支出", "预支到账", "报销到账", "退回公司", "调拨转入", "调拨转出"]
INCOME_TYPES = ["预支到账", "报销到账", "调拨转入", "项目支出"]
NEW, EDIT, SKIP = "＋ 新项目", "✏️ 识别有误，手动修改", "✖️ 不记这张"


def build(mode):
    cfg = json.loads((HERE / "config.json").read_text()) if mode in ("local", "localauto") else {}
    mock = mode in ("mock", "mockui")  # 对接本地模拟服务器
    auto = mode in ("mock", "localauto")  # 跳过所有弹窗，自动选“测试A”
    s = Shortcut()

    # ---------- 配置 ----------
    q = mode == "share"
    # 粘贴时可能带进引号、空格、逗号、换行，只保留字母数字和下划线
    s.setv("AppID", s.replace(s.text(cfg.get("app_id", "cli_mock" if mock else ""), question="App ID（飞书开放平台 → 凭证与基础信息，cli_ 开头）" if q else None), r'[^A-Za-z0-9_]', ""))
    s.setv("Secret", s.replace(s.text(cfg.get("app_secret", "mock" if mock else ""), question="App Secret（同一页面，一串字母数字）" if q else None), r'[^A-Za-z0-9_]', ""))
    mock_token = os.environ.get("MOCK_LINK", "https://x.feishu.cn/base/APPMOCKabcdefghijklmnopqrst")
    link = s.text((f"https://x.feishu.cn/base/{cfg['app_token']}" if cfg else mock_token) if not q else "",
                  question="多维表格“报销记账”的链接，或 config.json 里的 app_token（两种都行）" if q else None)
    # 既认整段链接（取 /base/ 后面那段），也认直接粘贴的表格 ID
    s.setv("App", s.group(s.first(s.match(r'(?:/base/|^\s*)([A-Za-z0-9]{20,})', link)), 1))
    s.setv("Base", s.text("http://127.0.0.1:8765/open-apis" if mock else "https://open.feishu.cn/open-apis"))
    s.setv("Z", s.add("detect.date", {"WFInput": att(s.text("1970-01-01 00:00:00 +0000"))}))

    # ---------- 图片来源：分享进来的截图，否则当场截屏 ----------
    g = s.if_(ext(), HAS_VALUE)
    s.setv("图片", ext())
    s.else_(g)
    s.add("delay", {"WFDelayTime": 1.0})  # 等双击背面的“Back Tap”横幅收起再截
    s.setv("图片", s.add("takescreenshot"))
    s.endif(g)

    # ---------- 登录飞书 ----------
    body = s.text('{"app_id":"', var("AppID"), '","app_secret":"', var("Secret"), '"}')
    r = s.http([var("Base"), "/auth/v3/tenant_access_token/internal"], "POST",
               headers=[("Content-Type", "application/json; charset=utf-8")], body=body)
    s.setv("登录结果", r)
    s.setv("Token", s.getv("tenant_access_token", var("登录结果")))
    g = s.if_(var("Token"), NO_VALUE)
    s.alert("飞书登录失败", "飞书返回：", s.getv("msg", var("登录结果")), "\n填入的 App ID：", var("AppID"),
            "\n\napp secret invalid：Secret 填错了\napp id not exist / invalid param：App ID 填错或两项填反了\n"
            "改法：删掉这个快捷指令，重新导入再填一次")
    s.add("exit")
    s.endif(g)
    AUTH = [("Authorization", ("Bearer ", var("Token"))), ("Content-Type", "application/json; charset=utf-8")]

    # ---------- 按表名找到“流水”“项目”两张表 ----------
    r = s.http([var("Base"), "/bitable/v1/apps/", var("App"), "/tables?page_size=100"], headers=AUTH)
    s.setv("表结果", s.getv("msg", r))
    ge = s.each(s.getv("data.items", r))
    s.setv("表名", s.getv("name", repeat_item()))
    s.setv("表ID", s.getv("table_id", repeat_item()))
    g = s.if_(var("表名"), IS, "流水"); s.setv("流水表", var("表ID")); s.endif(g)
    g = s.if_(var("表名"), IS, "项目"); s.setv("项目表", var("表ID")); s.endif(g)
    s.end_each(ge)
    g = s.if_(var("流水表"), NO_VALUE)
    s.alert("找不到“流水”表", "解析到的表格 ID：", var("App"), "\n飞书返回：", var("表结果"),
            "\n\n表格 ID 为空：链接或 ID 填错了，重新导入快捷指令再填一次。\n"
            "飞书返回无权限：在多维表格右上角 … → 更多 → 添加文档应用，加上“记账助手”。")
    s.add("exit")
    s.endif(g)

    # ---------- 读取进行中的项目 ----------
    r = s.http([var("Base"), "/bitable/v1/apps/", var("App"), "/tables/", var("项目表"), "/records?page_size=200"], headers=AUTH)
    ge = s.each(s.getv("data.items", r))
    s.setv("名", s.getv("fields.项目名称", repeat_item()))
    s.setv("状", s.getv("fields.状态", repeat_item()))
    g = s.if_(var("名"), HAS_VALUE)
    g2 = s.if_(var("状"), IS_NOT, "已结清")
    s.appendv("项目选项", var("名"))
    s.endif(g2)
    s.endif(g)
    s.end_each(ge)
    s.appendv("项目选项", s.text(NEW))
    # 上一次记账用的项目，作为默认项目
    q = s.text('{"field_names":["项目"],"sort":[{"field_name":"录入时间","desc":true}]}')
    r = s.http([var("Base"), "/bitable/v1/apps/", var("App"), "/tables/", var("流水表"), "/records/search?page_size=1"],
               "POST", headers=AUTH, body=q)
    s.setv("上次项目", s.text("未选择"))
    s.setv("上次命中", s.getv("fields.项目", s.first(s.getv("data.items", r))))
    g = s.if_(s.match(r'\S', var("上次命中")), HAS_VALUE); s.setv("上次项目", var("上次命中")); s.endif(g)

    # ---------- 逐张处理 ----------
    ge = s.each(var("图片"))
    s.setv("图", repeat_item())
    s.setv("原文", s.replace(s.add("extracttextfromimage", {"WFImage": att(var("图"))}), NOISE, ""))
    for n in ("符号", "金额", "前", "后", "备注"):
        s.setv(n, s.text(""))
    s.setv("说明", s.text("（未识别）"))

    # 商户：优先取金额上面一行；那一行不像商户名（如“交易详情”）时，取金额下面一行
    s.setv("后命中", s.first(s.match(AFTER, var("原文"))))
    g = s.if_(var("后命中"), HAS_VALUE)
    s.setv("后", s.group(var("后命中"), 1))
    g2 = s.if_(s.match(GOOD_DESC, var("后")), HAS_VALUE); s.setv("说明", var("后")); s.endif(g2)
    s.endif(g)
    s.setv("命中", s.first(s.match(AMT, var("原文"))))
    g = s.if_(var("命中"), HAS_VALUE)
    s.setv("符号", s.group(var("命中"), 2))
    s.setv("金额", s.replace(s.replace(s.group(var("命中"), 3), "．", "."), r'[^0-9.]', ""))
    s.setv("前", s.group(var("命中"), 1))
    g2 = s.if_(s.match(GOOD_DESC, var("前")), HAS_VALUE); s.setv("说明", var("前")); s.endif(g2)
    s.endif(g)
    s.setv("说明", s.replace(var("说明"), CLEAN_DESC, ""))

    # “商品”一栏写进备注（如“某某奶茶(某某店)-美团App-…”）
    s.setv("商品命中", s.first(s.match(GOODS, var("原文"))))
    g = s.if_(var("商品命中"), HAS_VALUE)
    s.setv("候选", s.group(var("商品命中"), 1))
    g2 = s.if_(s.match(LABELS, var("候选")), NO_VALUE); s.setv("备注", var("候选")); s.endif(g2)
    s.endif(g)

    # 时间：截图里有就用截图的；没认出来先记为现在，选完项目后让她填
    s.setv("日期待填", s.text("否"))
    s.setv("时间文本", s.first(s.match(TIME, var("原文"))))
    g = s.if_(var("时间文本"), HAS_VALUE)
    s.setv("时间文本", s.replace(s.replace(var("时间文本"), "[–—]", "-"), "：", ":"))
    s.setv("日期", s.add("detect.date", {"WFInput": att(var("时间文本"))}))
    s.else_(g)
    s.setv("日期", s.add("date", {"WFDateActionMode": "Current Date"}))
    s.setv("时间文本", s.text("⚠️ 没认出日期，选完项目后填一下"))
    s.setv("日期待填", s.text("是"))
    s.endif(g)

    # 支付平台：按关键词库依次判断（倒着写，排在前面的平台最后设置，优先级最高）
    s.setv("账户", s.text("其他"))
    for name, pattern in reversed(PLATFORM_RE):
        g = s.if_(s.match(pattern, var("原文")), HAS_VALUE); s.setv("账户", s.text(name)); s.endif(g)
    # 付款方式：“支付方式/付款方式”那一栏的内容，如“零钱”“招商银行储蓄卡(1234)”
    s.setv("付款方式", s.text(""))
    s.setv("付款命中", s.first(s.match(PAY_METHOD, var("原文"))))
    g = s.if_(var("付款命中"), HAS_VALUE)
    s.setv("候选", s.group(var("付款命中"), 1))
    g2 = s.if_(s.match(LABELS, var("候选")), NO_VALUE); s.setv("付款方式", s.replace(var("候选"), CLEAN_DESC, "")); s.endif(g2)
    s.endif(g)
    # 没取到（或取到的是标签名）就按内容格式找
    g = s.if_(s.match(r'\S', var("付款方式")), NO_VALUE)
    s.setv("付款内容", s.first(s.match(PAY_CONTENT, var("原文"))))
    g2 = s.if_(var("付款内容"), HAS_VALUE); s.setv("付款方式", s.replace(var("付款内容"), CLEAN_DESC, "")); s.endif(g2)
    s.endif(g)

    # ---------- 确认清单（仿钱迹）：列出识别到的信息，点哪行改哪行，最后确认提交 ----------
    s.setv("类型", s.text("项目支出"))
    g = s.if_(s.match(r'[+＋]', var("符号")), HAS_VALUE); s.setv("类型", s.text("预支到账")); s.endif(g)
    s.setv("取消", s.text("否"))
    if auto:
        s.setv("项目", s.text("测试A"))
    else:
        s.setv("项目", var("上次项目"))
        s.setv("完成", s.text("否"))

        def pick_project(prompt):
            """选项目；选了“新项目”就输入名字并在项目表里建好。"""
            s.setv("项目", s.add("choosefromlist", {"WFInput": att(var("项目选项")), "WFChooseFromListActionPrompt": ts(prompt)}))
            gn = s.if_(var("项目"), IS, NEW)
            s.setv("项目", s.replace(s.add("ask", {"WFAskActionPrompt": ts("新项目名称"), "WFInputType": "Text"}), r'["\\\r\n\t]', ""))
            nb = s.text('{"fields":{"项目名称":"', var("项目"), '","状态":"进行中"}}')
            s.http([var("Base"), "/bitable/v1/apps/", var("App"), "/tables/", var("项目表"), "/records"], "POST", headers=AUTH, body=nb)
            s.appendv("项目选项", var("项目"))
            s.endif(gn)

        def ask_amount():
            a = s.add("ask", {"WFAskActionPrompt": ts("金额（元，不用写正负号）"), "WFInputType": "Text",
                              "WFAskActionDefaultAnswer": ts(var("金额"))})
            s.setv("金额", s.replace(s.replace(a, "．", "."), r'[^0-9.]', ""))

        loop = s.add_group("repeat.count", {"WFRepeatCount": 15})
        g = s.if_(var("完成"), IS, "否")
        # —— 组装显示内容 ——
        g2 = s.if_(s.match(r'\d', var("金额")), HAS_VALUE)
        s.setv("金额显示", s.text(var("金额"), " 元"))
        g3 = s.if_(s.match(OUTFLOW, var("类型")), HAS_VALUE); s.setv("金额显示", s.text("-", var("金额"), " 元")); s.endif(g3)
        s.else_(g2)
        s.setv("金额显示", s.text("⚠️ 没认出来，点这里填"))
        s.endif(g2)
        # 有付款方式才在平台后面加“· 付款方式”
        s.setv("平台显示", var("账户"))
        g2 = s.if_(s.match(r'\S', var("付款方式")), HAS_VALUE); s.setv("平台显示", s.text(var("账户"), " · ", var("付款方式"))); s.endif(g2)
        s.setv("时间显示", s.add("format.date", {"WFDate": ts(var("日期")), "WFDateFormatStyle": "Custom",
                                                "WFDateFormat": "yyyy-MM-dd HH:mm:ss"}))
        g2 = s.if_(var("日期待填"), IS, "是"); s.setv("时间显示", s.text(var("时间显示"), " ⚠️ 没认出来，点这里改")); s.endif(g2)
        rows = s.text("📁 项目：", var("项目"), "\n💰 金额：", var("金额显示"), "\n🏷 类型：", var("类型"),
                      "\n🏪 说明：", var("说明"), "\n📝 备注：", var("备注"), "\n💳 平台：", var("平台显示"),
                      "\n⏰ 时间：", var("时间显示"), "\n✅ 确认提交\n❌ 不记这张")
        lst = s.add("text.split", {"text": ts(rows), "WFTextSeparator": "New Lines"})
        s.setv("点", s.add("choosefromlist", {"WFInput": att(lst), "WFChooseFromListActionPrompt": ts("✨ 请确认信息，点任一行修改")}))
        # —— 按点的那一行修改 ——
        def on(label):
            return s.if_(s.match("^[^：]*" + label, var("点")), HAS_VALUE)
        g2 = on("项目："); pick_project("记到哪个项目？"); s.endif(g2)
        g2 = on("金额："); ask_amount(); s.endif(g2)
        g2 = on("类型：")
        types = s.add("text.split", {"text": ts(s.text("\n".join(TYPES))), "WFTextSeparator": "New Lines"})
        s.setv("类型", s.add("choosefromlist", {"WFInput": att(types), "WFChooseFromListActionPrompt": ts("这笔是什么类型？")}))
        s.endif(g2)
        g2 = on("说明：")
        s.setv("说明", s.add("ask", {"WFAskActionPrompt": ts("说明 / 商户"), "WFInputType": "Text", "WFAskActionDefaultAnswer": ts(var("说明"))}))
        s.endif(g2)
        g2 = on("备注：")
        s.setv("备注", s.add("ask", {"WFAskActionPrompt": ts("备注"), "WFInputType": "Text", "WFAskActionDefaultAnswer": ts(var("备注"))}))
        s.endif(g2)
        g2 = on("平台：")
        plats = s.add("text.split", {"text": ts(s.text("微信\n支付宝\n银行卡\n现金\n其他")), "WFTextSeparator": "New Lines"})
        s.setv("账户", s.add("choosefromlist", {"WFInput": att(plats), "WFChooseFromListActionPrompt": ts("支付平台")}))
        s.setv("付款方式", s.add("ask", {"WFAskActionPrompt": ts("付款方式（如 零钱、招商银行储蓄卡(1234)）"), "WFInputType": "Text",
                                       "WFAskActionDefaultAnswer": ts(var("付款方式"))}))
        s.endif(g2)
        g2 = on("时间：")
        dft = s.add("format.date", {"WFDate": ts(var("日期")), "WFDateFormatStyle": "Custom", "WFDateFormat": "yyyy-MM-dd HH:mm:ss"})
        ans = s.add("ask", {"WFAskActionPrompt": ts("支付时间（看截图填，如 2026-12-08 14:47:32）"), "WFInputType": "Text",
                            "WFAskActionDefaultAnswer": ts(dft)})
        s.setv("新日期", s.add("detect.date", {"WFInput": att(ans)}))
        g3 = s.if_(var("新日期"), HAS_VALUE); s.setv("日期", var("新日期")); s.setv("日期待填", s.text("否")); s.endif(g3)
        s.endif(g2)
        g2 = on("确认提交")
        g3 = s.if_(s.match(r'\d', var("金额")), NO_VALUE); ask_amount(); s.endif(g3)
        g3 = s.if_(var("项目"), IS, "未选择"); pick_project("还没选项目，记到哪个项目？"); s.endif(g3)
        s.setv("完成", s.text("是"))
        # 查重：飞书里有没有同一天、同金额（带正负号）的记录
        s.setv("查重金额", var("金额"))
        g3 = s.if_(s.match(OUTFLOW, var("类型")), HAS_VALUE); s.setv("查重金额", s.text("-", var("金额"))); s.endif(g3)
        sec = s.add("gettimebetweendates", {"WFInput": ts(var("日期")), "WFTimeUntilFromDate": ts(var("Z")), "WFTimeUntilUnit": "Seconds"})
        qb = s.text('{"field_names":["说明"],"filter":{"conjunction":"and","conditions":['
                    '{"field_name":"金额","operator":"is","value":["', var("查重金额"), '"]},'
                    '{"field_name":"日期","operator":"is","value":["ExactDate","', sec, '000"]}]}}')
        s.setv("查重结果", s.http([var("Base"), "/bitable/v1/apps/", var("App"), "/tables/", var("流水表"), "/records/search?page_size=1"],
                                 "POST", headers=AUTH, body=qb))
        s.setv("重复数", s.getv("data.total", var("查重结果")))
        g3 = s.if_(s.match(r'^[1-9]', var("重复数")), HAS_VALUE)
        s.setv("重复说明", s.getv("text", s.first(s.getv("fields.说明", s.first(s.getv("data.items", var("查重结果")))))))
        day = s.add("format.date", {"WFDate": ts(var("日期")), "WFDateFormatStyle": "Custom", "WFDateFormat": "yyyy-MM-dd"})
        opts3 = s.add("text.split", {"text": ts(s.text("仍然记这笔\n不记了\n返回修改")), "WFTextSeparator": "New Lines"})
        s.setv("重复选择", s.add("choosefromlist", {"WFInput": att(opts3), "WFChooseFromListActionPrompt": ts(
            "⚠️ 可能重复：", day, " 已有 ", var("重复数"), " 笔 ", var("查重金额"), " 元的记录（", var("重复说明"), "）。还要记吗？")}))
        g4 = s.if_(var("重复选择"), IS, "不记了"); s.setv("取消", s.text("是")); s.endif(g4)
        g4 = s.if_(var("重复选择"), IS, "返回修改"); s.setv("完成", s.text("否")); s.endif(g4)
        s.endif(g3)
        s.endif(g2)
        g2 = on("不记这张"); s.setv("完成", s.text("是")); s.setv("取消", s.text("是")); s.endif(g2)
        s.endif(g)
        s.end_group(loop)
        # 点了 15 次还没确认：按当前信息提交

    # ---------- 写入 ----------
    g = s.if_(var("取消"), IS, "否")
    s.setv("报销状态", s.text("未提交"))
    g2 = s.if_(var("类型"), IS_NOT, "项目支出"); s.setv("报销状态", s.text("不报销")); s.endif(g2)
    # 兜底：金额还是空的就记 0，避免整笔写入失败（之后可在飞书里改）
    g2 = s.if_(s.match(r'\d', var("金额")), NO_VALUE); s.setv("金额", s.text("0")); s.endif(g2)
    # 钱出去的（支出、退回公司、调拨转出）记负数，进来的记正数
    g2 = s.if_(s.match(OUTFLOW, var("类型")), HAS_VALUE); s.setv("金额", s.text("-", var("金额"))); s.endif(g2)
    s.setv("秒", s.add("gettimebetweendates", {"WFInput": ts(var("日期")), "WFTimeUntilFromDate": ts(var("Z")),
                                                "WFTimeUntilUnit": "Seconds"}))

    # 上传截图
    s.setv("JPG", s.add("image.convert", {"WFInput": att(var("图")), "WFImageFormat": "JPEG",
                                          "WFImageCompressionQuality": 0.5, "WFImagePreserveMetadata": False}))
    size = s.add("format.filesize", {"WFFileSize": att(s.add("properties.files", {"WFInput": att(var("JPG")), "WFContentItemPropertyName": "File Size"})),
                                     "WFFileSizeFormat": "Bytes", "WFFileSizeIncludeUnits": False})
    s.setv("大小", s.replace(size, r'[^0-9]', ""))
    form = {"Value": {"WFDictionaryFieldValueItems": [
        {"WFItemType": 0, "WFKey": ts("file_name"), "WFValue": ts("截图.jpg")},
        {"WFItemType": 0, "WFKey": ts("parent_type"), "WFValue": ts("bitable_image")},
        {"WFItemType": 0, "WFKey": ts("parent_node"), "WFValue": ts(var("App"))},
        {"WFItemType": 0, "WFKey": ts("size"), "WFValue": ts(var("大小"))},
        {"WFItemType": 5, "WFKey": ts("file"), "WFValue": {"Value": att(var("JPG")), "WFSerializationType": "WFTokenAttachmentParameterState"}},
    ]}, "WFSerializationType": "WFDictionaryFieldValue"}
    up = s.http([var("Base"), "/drive/v1/medias/upload_all"], "POST",
                headers=[("Authorization", ("Bearer ", var("Token")))], form=form)
    s.setv("附件", s.getv("data.file_token", up))
    s.setv("附件片段", s.text(""))
    g2 = s.if_(var("附件"), HAS_VALUE)
    s.setv("附件片段", s.text(',"截图":[{"file_token":"', var("附件"), '"}]'))
    s.endif(g2)

    # 文本清洗，防止破坏 JSON
    s.setv("说明J", s.replace(s.replace(var("说明"), r'["\\]', "'"), r'[\r\n\t]+', " "))
    s.setv("原文J", s.replace(s.replace(var("原文"), r'["\\]', "'"), r'[\r\n\t]+', " | "))
    s.setv("项目J", s.replace(var("项目"), r'["\\\r\n\t]', ""))
    s.setv("备注J", s.replace(s.replace(var("备注"), r'["\\]', "'"), r'[\r\n\t]+', " "))
    s.setv("付款J", s.replace(s.replace(var("付款方式"), r'["\\]', "'"), r'[\r\n\t]+', " "))

    rec = s.text('{"fields":{"说明":"', var("说明J"), '","日期":', var("秒"), '000,"金额":', var("金额"),
                 ',"项目":"', var("项目J"), '","类型":"', var("类型"), '","支付账户":"', var("账户"),
                 '","报销状态":"', var("报销状态"), '","付款方式":"', var("付款J"), '","备注":"', var("备注J"), '","识别原文":"', var("原文J"), '"',
                 var("附件片段"), '}}')
    r = s.http([var("Base"), "/bitable/v1/apps/", var("App"), "/tables/", var("流水表"), "/records"], "POST", headers=AUTH, body=rec)
    s.setv("结果", s.getv("msg", r))
    g2 = s.if_(var("结果"), IS, "success")
    s.notify("已记一笔", var("金额"), " 元 ", var("说明"), " → ", var("项目"), "（", var("类型"), "）")
    s.else_(g2)
    if auto:
        s.notify("写入失败", var("结果"))
    else:
        s.alert("写入失败", "飞书返回：", var("结果"), "\n金额：", var("金额"), "\n可以稍后在飞书表格里手动补这一笔。")
    s.endif(g2)
    s.endif(g)
    s.end_each(ge)
    return s


def main():
    mode = next((a[2:] for a in sys.argv[1:] if a in ("--local", "--localauto", "--mock", "--mockui")), "share")
    name = {"share": "报销记一笔", "local": "报销记一笔-本机测试", "mock": "报销记一笔-模拟", "mockui": "报销记一笔-模拟交互", "localauto": "报销记一笔-真实自动测试"}[mode]
    OUT.mkdir(exist_ok=True)
    raw = OUT / f"{name}-unsigned.shortcut"
    signed = OUT / f"{name}.shortcut"
    build(mode).save(raw, share_sheet=True, color=4271458815, glyph=59446)
    subprocess.run(["shortcuts", "sign", "--mode", "anyone", "--input", str(raw), "--output", str(signed)], check=True)
    raw.unlink()
    print(signed)


if __name__ == "__main__":
    main()
