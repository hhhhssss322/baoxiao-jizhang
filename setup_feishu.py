#!/usr/bin/env python3
"""在飞书多维表格里自动建好“流水”和“项目”两张表。可重复运行：已有的表和字段会跳过。

用法：python3 setup_feishu.py            # 建表
      python3 setup_feishu.py --selftest # 建表后写入示例数据，检查汇总公式，再删除示例数据
"""
import json, sys, time, urllib.request, urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
CFG_PATH = HERE / "config.json"
BASE = "https://open.feishu.cn/open-apis"

T_TEXT, T_NUM, T_SELECT, T_DATE, T_ATTACH, T_FORMULA, T_CREATED = 1, 2, 3, 5, 17, 20, 1001

TYPES = ["项目支出", "预支到账", "报销到账", "退回公司", "调拨转入", "调拨转出"]
ACCOUNTS = ["支付宝", "微信", "银行卡", "现金", "其他"]
STATUSES = ["未提交", "已提交", "已报销", "不报销"]


def opts(names):
    return {"options": [{"name": n} for n in names]}


LEDGER_FIELDS = [  # 第一个是主字段
    ("说明", T_TEXT, None),
    ("日期", T_DATE, {"date_formatter": "yyyy/MM/dd HH:mm", "auto_fill": False}),
    ("金额", T_NUM, {"formatter": "0.00"}),
    ("项目", T_SELECT, {"options": []}),
    ("类型", T_SELECT, opts(TYPES)),
    ("支付账户", T_SELECT, opts(ACCOUNTS)),
    ("报销状态", T_SELECT, opts(STATUSES)),
    ("截图", T_ATTACH, None),
    ("备注", T_TEXT, None),
    ("识别原文", T_TEXT, None),
    ("录入时间", T_CREATED, {"date_formatter": "yyyy/MM/dd HH:mm"}),
    ("付款方式", T_TEXT, None),
    # 汇总用：按类型统一正负号。手动录入时金额忘了写负号也不会算错
    ("计算金额", T_FORMULA,
     'IF(OR([类型]="项目支出",[类型]="退回公司",[类型]="调拨转出"),-ABS([金额]),ABS([金额]))'),
]
OUTFLOW_TYPES = {"项目支出", "退回公司", "调拨转出"}


def sum_expr(cond=None):
    c = f"&&{cond}" if cond else ""
    return f'[流水].FILTER(CurrentValue.[项目]=[项目名称]{c}).[计算金额].SUM()'


def type_sum(t):
    return sum_expr(f'CurrentValue.[类型]="{t}"')


# 金额带正负号：钱进来为正，出去为负。结余 = 这个项目所有流水的和
PROJECT_FIELDS = [
    ("项目名称", T_TEXT, None),
    ("状态", T_SELECT, opts(["进行中", "已结清"])),
    ("预支合计", T_FORMULA, type_sum("预支到账")),
    ("支出合计", T_FORMULA, type_sum("项目支出")),
    ("调拨净额", T_FORMULA, sum_expr('(CurrentValue.[类型]="调拨转入"||CurrentValue.[类型]="调拨转出")')),
    ("报销到账", T_FORMULA, type_sum("报销到账")),
    ("退回公司", T_FORMULA, type_sum("退回公司")),
    ("结余", T_FORMULA, sum_expr()),
    ("未提交报销", T_FORMULA, "-(" + sum_expr('CurrentValue.[类型]="项目支出"&&CurrentValue.[报销状态]="未提交"') + ")"),
    ("结论", T_FORMULA,
     'IF([结余]>0,"手里还有公司的钱 "&TEXT([结余],"0.00")&"，需退回或冲抵",'
     'IF([结余]<0,"公司应付她 "&TEXT(-[结余],"0.00"),"已结清"))'),
]


class Feishu:
    def __init__(self, cfg):
        self.cfg = cfg
        self.app = cfg["app_token"]
        self.token = None

    def req(self, method, path, body=None, auth=True):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(BASE + path, data=data, method=method)
        r.add_header("Content-Type", "application/json; charset=utf-8")
        if auth:
            r.add_header("Authorization", "Bearer " + self.token)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                out = json.loads(resp.read())
        except urllib.error.HTTPError as e:
            out = json.loads(e.read() or b"{}")
        if out.get("code", 0) != 0:
            raise RuntimeError(f"{method} {path} 失败：code={out.get('code')} msg={out.get('msg')}")
        return out.get("data", out)

    def login(self):
        out = self.req("POST", "/auth/v3/tenant_access_token/internal",
                       {"app_id": self.cfg["app_id"], "app_secret": self.cfg["app_secret"]}, auth=False)
        self.token = out["tenant_access_token"]

    def tables(self):
        return {t["name"]: t["table_id"] for t in self.req("GET", f"/bitable/v1/apps/{self.app}/tables?page_size=100")["items"]}

    def fields(self, tid):
        items = self.req("GET", f"/bitable/v1/apps/{self.app}/tables/{tid}/fields?page_size=100")["items"]
        return {f["field_name"]: f for f in items}

    def field_body(self, name, typ, prop):
        body = {"field_name": name, "type": typ}
        if typ == T_FORMULA:
            body["property"] = {"formatter": "" if name == "结论" else "0.00", "formula_expression": prop}
        elif prop is not None:
            body["property"] = prop
        return body

    def ensure_table(self, name, spec):
        tabs = self.tables()
        if name not in tabs:
            primary = spec[0]
            tid = self.req("POST", f"/bitable/v1/apps/{self.app}/tables",
                           {"table": {"name": name, "default_view_name": "全部",
                                      "fields": [self.field_body(*primary)]}})["table_id"]
            print(f"  新建表：{name}")
        else:
            tid = tabs[name]
            print(f"  已有表：{name}")
        have = self.fields(tid)
        # 主字段改名（新建表时主字段可能叫“多行文本”之类）
        prim = next(f for f in have.values() if f.get("is_primary"))
        if prim["field_name"] != spec[0][0]:
            self.req("PUT", f"/bitable/v1/apps/{self.app}/tables/{tid}/fields/{prim['field_id']}",
                     self.field_body(spec[0][0], spec[0][1], spec[0][2]))
        have = self.fields(tid)
        for name_, typ, prop in spec[1:]:
            if name_ in have:
                if typ == T_FORMULA:  # 公式字段每次都按最新定义更新
                    self.req("PUT", f"/bitable/v1/apps/{self.app}/tables/{tid}/fields/{have[name_]['field_id']}",
                             self.field_body(name_, typ, prop))
                continue
            self.req("POST", f"/bitable/v1/apps/{self.app}/tables/{tid}/fields", self.field_body(name_, typ, prop))
            print(f"    + 字段 {name_}")
        return tid

    def records(self, tid):
        out, page = [], ""
        while True:
            d = self.req("GET", f"/bitable/v1/apps/{self.app}/tables/{tid}/records?page_size=500" + (f"&page_token={page}" if page else ""))
            out += d.get("items") or []
            if not d.get("has_more"):
                return out
            page = d["page_token"]

    def add(self, tid, fields):
        return self.req("POST", f"/bitable/v1/apps/{self.app}/tables/{tid}/records", {"fields": fields})["record"]["record_id"]

    def delete(self, tid, rid):
        self.req("DELETE", f"/bitable/v1/apps/{self.app}/tables/{tid}/records/{rid}")


def drop_empty_default_table(fs):
    tabs = fs.tables()
    for name in ("数据表", "Table", "表格"):
        tid = tabs.get(name)
        if not tid or len(tabs) <= 1:
            continue
        if all(not any(v not in (None, "", []) for v in (r.get("fields") or {}).values()) for r in fs.records(tid)):
            fs.req("DELETE", f"/bitable/v1/apps/{fs.app}/tables/{tid}")
            print(f"  删除了空的默认表：{name}")


def hide_fields(fs, tid, names):
    """在“流水”表的表格视图里隐藏辅助列（隐藏失败不影响使用）。"""
    ids = [f["field_id"] for n, f in fs.fields(tid).items() if n in names]
    for v in fs.req("GET", f"/bitable/v1/apps/{fs.app}/tables/{tid}/views?page_size=100")["items"]:
        if v.get("view_type") != "grid":
            continue
        try:
            fs.req("PATCH", f"/bitable/v1/apps/{fs.app}/tables/{tid}/views/{v['view_id']}",
                   {"property": {"hidden_fields": ids}})
            print(f"  视图“{v.get('view_name')}”已隐藏：{'、'.join(names)}")
        except RuntimeError as e:
            print(f"  （隐藏辅助列失败，不影响使用：{e}）")


def fix_signs(fs, tid):
    """把已有记录里写成正数的支出 / 退回公司 / 调拨转出改成负数。"""
    n = 0
    for r in fs.records(tid):
        f = r["fields"]
        try:
            amt = float(f.get("金额"))  # 飞书有时把数字返回成文字
        except (TypeError, ValueError):
            continue
        if f.get("类型") in OUTFLOW_TYPES and amt > 0:
            fs.req("PUT", f"/bitable/v1/apps/{fs.app}/tables/{tid}/records/{r['record_id']}", {"fields": {"金额": -amt}})
            n += 1
    if n:
        print(f"  已把 {n} 条支出类记录的金额改成负数")


def selftest(fs, ledger, proj):
    now = int(time.time() * 1000)
    made = []
    try:
        made.append((proj, fs.add(proj, {"项目名称": "测试A", "状态": "进行中"})))
        made.append((proj, fs.add(proj, {"项目名称": "测试B", "状态": "进行中"})))
        # 测试B 的支出故意写成正数，检验“忘了写负号”也能算对
        rows = [("测试A", "预支到账", 5000), ("测试A", "项目支出", -3000), ("测试B", "项目支出", 2500)]
        for p, t, amt in rows:
            made.append((ledger, fs.add(ledger, {"说明": "自检", "日期": now, "金额": amt, "项目": p, "类型": t,
                                                 "支付账户": "支付宝", "报销状态": "未提交"})))
        time.sleep(2)
        got = {r["fields"].get("项目名称"): r["fields"] for r in fs.records(proj)}

        def num(v):
            if isinstance(v, dict):
                v = v.get("value")
            if isinstance(v, list):
                v = v[0] if v else None
            return float(v) if v not in (None, "") else None

        ok = (num(got["测试A"].get("结余")) == 2000 and num(got["测试B"].get("结余")) == -2500
              and num(got["测试A"].get("支出合计")) == -3000 and num(got["测试B"].get("未提交报销")) == 2500)
        print("  测试A 支出合计:", got["测试A"].get("支出合计"), "| 测试B 未提交报销:", got["测试B"].get("未提交报销"))
        print("  测试A 结余:", got["测试A"].get("结余"), "| 测试B 结余:", got["测试B"].get("结余"))
        print("  测试B 结论:", got["测试B"].get("结论"))
        print("  自检", "通过 ✅" if ok else "未通过 ❌（汇总公式需要调整）")
        return ok
    finally:
        for tid, rid in reversed(made):
            fs.delete(tid, rid)
        remove_options(fs, ledger, "项目", {"测试A", "测试B"})


def remove_options(fs, tid, field_name, names):
    f = fs.fields(tid)[field_name]
    opts = (f.get("property") or {}).get("options") or []
    keep = [o for o in opts if o["name"] not in names]
    if len(keep) != len(opts):
        fs.req("PUT", f"/bitable/v1/apps/{fs.app}/tables/{tid}/fields/{f['field_id']}",
               {"field_name": field_name, "type": f["type"], "property": {"options": keep}})


def main():
    cfg = json.loads(CFG_PATH.read_text())
    if not all(cfg.get(k) for k in ("app_id", "app_secret", "app_token")):
        sys.exit("config.json 还没填完整，请先按《飞书设置步骤.md》操作。")
    fs = Feishu(cfg)
    fs.login()
    print("登录飞书成功")
    ledger = fs.ensure_table("流水", LEDGER_FIELDS)
    proj = fs.ensure_table("项目", PROJECT_FIELDS)
    drop_empty_default_table(fs)
    hide_fields(fs, ledger, ["计算金额"])
    fix_signs(fs, ledger)
    cfg["ledger_table"], cfg["project_table"] = ledger, proj
    CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    print(f"表格 ID 已写回 config.json：流水={ledger} 项目={proj}")
    if "--selftest" in sys.argv:
        selftest(fs, ledger, proj)


if __name__ == "__main__":
    main()
