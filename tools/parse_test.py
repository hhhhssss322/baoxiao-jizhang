"""用和快捷指令完全相同的规则（从 build_shortcut.py 引用）解析识别原文，调规则时用。

python3 tools/parse_test.py --feishu                         # 拿飞书“流水”表里每条记录的“识别原文”（手机真实识别结果）来测
swift tools/ocr.swift samples/*.png | python3 tools/parse_test.py   # 用 Mac 识别截图来测（Mac 识别的行序可能和手机不同）
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from build_shortcut import (AMT, AFTER, GOOD_DESC, CLEAN_DESC, GOODS, TIME, PLATFORM_RE, PAY_METHOD, LABELS, PAY_CONTENT, NOISE)


def parse(text):
    text = re.sub(NOISE, "", text + "\n")
    desc = "（未识别）"
    m_after = re.search(AFTER, text)
    if m_after and re.search(GOOD_DESC, m_after.group(1)):
        desc = m_after.group(1)
    m = re.search(AMT, text)
    sign = amount = ""
    if m:
        sign, amount = m.group(2), re.sub(r'[^0-9.]', "", m.group(3).replace("．", "."))
        if m.group(1) and re.search(GOOD_DESC, m.group(1)):
            desc = m.group(1)
    desc = re.sub(CLEAN_DESC, "", desc)
    goods = re.search(GOODS, text)
    t = re.search(TIME, text)
    acct = next((name for name, pat in PLATFORM_RE if re.search(pat, text)), "其他")
    pay = re.search(PAY_METHOD, text)
    pay = re.sub(CLEAN_DESC, "", pay.group(1)) if pay and not re.search(LABELS, pay.group(1)) else ""
    if not re.search(r'\S', pay):
        pc = re.search(PAY_CONTENT, text)
        pay = re.sub(CLEAN_DESC, "", pc.group(0)) if pc else ""
    if goods and re.search(LABELS, goods.group(1)):
        goods = None
    income = bool(re.search(r'[+＋]', sign))
    return {
        "说明": desc,
        "金额": (amount if income else "-" + amount) if amount else "未识别（会让她手动填）",
        "类型": "收入（会问是预支还是报销到账）" if income else "项目支出",
        "日期": re.sub(r'[–—]', '-', t.group(0)).replace("：", ":") if t else "未识别（会让她填）",
        "支付账户": acct,
        "付款方式": pay,
        "备注": goods.group(1) if goods else "",
    }


def from_feishu():
    import setup_feishu as sf
    cfg = json.loads((ROOT / "config.json").read_text())
    fs = sf.Feishu(cfg); fs.login()
    for r in fs.records(cfg["ledger_table"]):
        raw = r["fields"].get("识别原文")
        if isinstance(raw, list):
            raw = "".join(x.get("text", "") for x in raw)
        if raw:
            yield r["fields"].get("说明"), raw.replace(" | ", "\n")


def from_stdin():
    for block in re.split(r'^===== ', sys.stdin.read(), flags=re.M):
        if block.strip():
            name, _, body = block.partition("\n")
            yield name, body


if __name__ == "__main__":
    src = from_feishu() if "--feishu" in sys.argv else from_stdin()
    for name, text in src:
        print(f"== {name}")
        for k, v in parse(text).items():
            print(f"   {k}: {v}")
