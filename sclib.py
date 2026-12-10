"""生成 iOS / macOS 快捷指令（.shortcut plist）的小工具库。"""
import plistlib, uuid as _uuid

OBJ = "￼"

# 条件代码
IS, IS_NOT, CONTAINS, HAS_VALUE, NO_VALUE = 4, 5, 99, 100, 101


def U():
    return str(_uuid.uuid4()).upper()


def var(name):
    return {"Type": "Variable", "VariableName": name}


def ext():
    return {"Type": "ExtensionInput"}


def repeat_item():
    return {"Type": "Variable", "VariableName": "Repeat Item"}


def att(tok):
    return {"Value": tok, "WFSerializationType": "WFTextTokenAttachment"}


def ts(*parts):
    """文本 + 变量混排。parts 里字符串原样放，dict 视为变量。位置按 UTF-16 计。"""
    s, rng, pos = "", {}, 0
    for p in parts:
        if isinstance(p, str):
            s += p
            pos += len(p.encode("utf-16-le")) // 2
        else:
            rng[f"{{{pos}, 1}}"] = p
            s += OBJ
            pos += 1
    return {"Value": {"string": s, "attachmentsByRange": rng}, "WFSerializationType": "WFTextTokenString"}


def dict_field(items):
    """items: [(key, value_parts_tuple)]，值都是文本。"""
    out = []
    for k, v in items:
        v = v if isinstance(v, tuple) else (v,)
        out.append({"WFItemType": 0, "WFKey": ts(k), "WFValue": ts(*v)})
    return {"Value": {"WFDictionaryFieldValueItems": out}, "WFSerializationType": "WFDictionaryFieldValue"}


class Shortcut:
    def __init__(self):
        self.actions, self.questions = [], []

    def add(self, ident, params=None):
        u = U()
        p = {"UUID": u}
        p.update(params or {})
        self.actions.append({"WFWorkflowActionIdentifier": "is.workflow.actions." + ident, "WFWorkflowActionParameters": p})
        return {"Type": "ActionOutput", "OutputUUID": u, "OutputName": ident}

    # ---- 常用动作 ----
    def text(self, *parts, question=None):
        o = self.add("gettext", {"WFTextActionText": ts(*parts)})
        if question:
            self.questions.append({"ActionIndex": len(self.actions) - 1, "Category": "Parameter",
                                   "DefaultValue": "", "ParameterKey": "WFTextActionText", "Text": question})
        return o

    def setv(self, name, tok):
        self.add("setvariable", {"WFVariableName": name, "WFInput": att(tok)})

    def appendv(self, name, tok):
        self.add("appendvariable", {"WFVariableName": name, "WFInput": att(tok)})

    def getv(self, key, tok):
        return self.add("getvalueforkey", {"WFInput": att(tok), "WFDictionaryKey": key, "WFGetDictionaryValueType": "Value"})

    def match(self, pattern, tok):
        return self.add("text.match", {"WFMatchTextPattern": pattern, "text": ts(tok), "WFMatchTextCaseSensitive": False})

    def first(self, tok):
        return self.add("getitemfromlist", {"WFInput": att(tok), "WFItemSpecifier": "First Item"})

    def group(self, tok, idx):
        return self.add("text.match.getgroup", {"matches": att(tok), "WFGetGroupType": "Group At Index", "WFGroupIndex": idx})

    def replace(self, tok, find, repl, regex=True):
        return self.add("text.replace", {"WFInput": ts(tok), "WFReplaceTextFind": find, "WFReplaceTextReplace": repl,
                                         "WFReplaceTextRegularExpression": regex, "WFReplaceTextCaseSensitive": True})

    def http(self, url_parts, method="GET", headers=None, body=None, form=None):
        p = {"WFURL": ts(*url_parts), "WFHTTPMethod": method, "ShowHeaders": True}
        if headers:
            p["WFHTTPHeaders"] = dict_field(headers)
        if body is not None:  # 原样发送一段文本
            p["WFHTTPBodyType"] = "File"
            p["WFRequestVariable"] = att(body)
        if form is not None:
            p["WFHTTPBodyType"] = "Form"
            p["WFFormValues"] = form
        return self.add("downloadurl", p)

    def notify(self, title, *body):
        self.add("notification", {"WFNotificationActionTitle": ts(title), "WFNotificationActionBody": ts(*body),
                                  "WFNotificationActionSound": True})

    def alert(self, title, *msg):
        self.add("alert", {"WFAlertActionTitle": ts(title), "WFAlertActionMessage": ts(*msg),
                           "WFAlertActionCancelButtonShown": False})

    # ---- 控制流 ----
    def if_(self, tok, cond, value=None):
        """只用“有值 / 没有值”两种条件（新版快捷指令不认生成的比较值）；
        需要比较文本时，用 IS / IS_NOT 会自动改成“正则匹配后判断有没有值”。"""
        if cond in (IS, IS_NOT):
            import re
            tok = self.match("^" + re.escape(value) + "$", tok)
            cond = HAS_VALUE if cond == IS else NO_VALUE
        g = U()
        self.add("conditional", {"GroupingIdentifier": g, "WFControlFlowMode": 0, "WFCondition": cond,
                                 "WFInput": {"Type": "Variable", "Variable": att(tok)}})
        return g

    def else_(self, g):
        self.add("conditional", {"GroupingIdentifier": g, "WFControlFlowMode": 1})

    def endif(self, g):
        self.add("conditional", {"GroupingIdentifier": g, "WFControlFlowMode": 2})

    def add_group(self, ident, params):
        """开始一个带结束块的动作组（如“重复 N 次”）。"""
        g = U()
        p = {"GroupingIdentifier": g, "WFControlFlowMode": 0}
        p.update(params)
        self.add(ident, p)
        return (ident, g)

    def end_group(self, grp):
        ident, g = grp
        self.add(ident, {"GroupingIdentifier": g, "WFControlFlowMode": 2})

    def each(self, tok):
        g = U()
        self.add("repeat.each", {"GroupingIdentifier": g, "WFControlFlowMode": 0, "WFInput": att(tok)})
        return g

    def end_each(self, g):
        self.add("repeat.each", {"GroupingIdentifier": g, "WFControlFlowMode": 2})

    # ---- 输出 ----
    def save(self, path, share_sheet=True, color=4282601983, glyph=59511):
        wf = {
            "WFWorkflowClientVersion": "3607.0.2",
            "WFWorkflowMinimumClientVersion": 900,
            "WFWorkflowMinimumClientVersionString": "900",
            "WFWorkflowIcon": {"WFWorkflowIconStartColor": color, "WFWorkflowIconGlyphNumber": glyph},
            "WFWorkflowTypes": ["ActionExtension"] if share_sheet else [],
            "WFWorkflowInputContentItemClasses": ["WFImageContentItem", "WFGenericFileContentItem"],
            "WFWorkflowHasShortcutInputVariables": True,
            "WFWorkflowImportQuestions": self.questions,
            "WFWorkflowActions": self.actions,
        }
        with open(path, "wb") as f:
            plistlib.dump(wf, f, fmt=plistlib.FMT_BINARY)
