"""零依赖的 YAML 子集解析 / 输出。

只覆盖解析和生成 Clash / mihomo 配置实际会用到的语法：

* 块映射、块序列、任意层嵌套
* 行内流式映射 / 序列：``{name: a, udp: true}``、``[a, b]``
* 裸标量、单引号、双引号（含转义）、行尾注释
* 文档头 ``---`` / ``...``
* 块标量 ``|`` 与 ``>``（作为普通字符串收集）
* 布尔、null、整数、浮点自动识别

不支持：锚点 ``&`` / 别名 ``*``、标签 ``!``、多文档、复杂折叠指示符。
遇到不支持的写法会抛 ``YamlMiniError``，由调用方决定是否跳过这一份配置。
"""

from __future__ import annotations

import json
import re

__all__ = ["YamlMiniError", "loads", "dumps"]


class YamlMiniError(ValueError):
    """YAML 子集解析失败。"""


_NULLS = {"", "~", "null", "Null", "NULL"}
_TRUES = {"true", "True", "TRUE", "yes", "Yes", "YES", "on", "On", "ON"}
_FALSES = {"false", "False", "FALSE", "no", "No", "NO", "off", "Off", "OFF"}
_INT_RE = re.compile(r"^[-+]?\d+$")
_FLOAT_RE = re.compile(r"^[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?$")


# --------------------------------------------------------------------------- #
# 预处理
# --------------------------------------------------------------------------- #
def _strip_comment(line: str) -> str:
    """去掉行尾注释，引号内的 ``#`` 保留。"""
    out = []
    quote = None
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote:
            out.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < n:
                out.append(line[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
        i += 1
    return "".join(out)


def _prepare(text: str) -> list:
    """把原文切成 [(缩进, 内容)]，丢掉空行与纯注释行。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "  ")
    lines = []
    for raw in text.split("\n"):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped in ("---", "..."):
            continue
        body = _strip_comment(raw).rstrip()
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip(" "))
        lines.append([indent, body[indent:]])
    return lines


# --------------------------------------------------------------------------- #
# 标量
# --------------------------------------------------------------------------- #
def _unquote_double(s: str) -> str:
    if not s.startswith('"'):
        return s
    end = 1
    while end < len(s):
        if s[end] == "\\":
            end += 2
            continue
        if s[end] == '"':
            break
        end += 1
    else:
        raise YamlMiniError("双引号未闭合: %r" % s)
    try:
        return json.loads(s[: end + 1])
    except ValueError:  # 极少见的 YAML 专有转义，退化成裸字符串
        return s[1:end]


def _unquote_single(s: str) -> str:
    if not s.startswith("'"):
        return s
    i = 1
    out = []
    while i < len(s):
        if s[i] == "'":
            if i + 1 < len(s) and s[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out)
        out.append(s[i])
        i += 1
    raise YamlMiniError("单引号未闭合: %r" % s)


def _typed(raw: str):
    """裸标量转成 Python 值。"""
    if raw in _NULLS:
        return None
    if raw in _TRUES:
        return True
    if raw in _FALSES:
        return False
    if _INT_RE.match(raw):
        return int(raw)
    if _FLOAT_RE.match(raw):
        return float(raw) if ("." in raw or "e" in raw or "E" in raw) else int(raw)
    return raw


def _parse_scalar(s: str):
    s = s.strip()
    if not s:
        return None
    if s[0] in "[{":
        value, end = _flow_value(s, 0)
        return value
    if s[0] == '"':
        return _unquote_double(s)
    if s[0] == "'":
        return _unquote_single(s)
    if s == "~" or s in _NULLS:
        return None
    return _typed(s)


# --------------------------------------------------------------------------- #
# 流式写法
# --------------------------------------------------------------------------- #
def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t":
        i += 1
    return i


def _read_quoted(s: str, i: int):
    quote = s[i]
    j = i + 1
    while j < len(s):
        if s[j] == "\\" and quote == '"':
            j += 2
            continue
        if s[j] == quote:
            break
        j += 1
    else:
        raise YamlMiniError("引号未闭合: %r" % s)
    chunk = s[i : j + 1]
    value = _unquote_double(chunk) if quote == '"' else _unquote_single(chunk)
    return value, j + 1


def _flow_value(s: str, i: int):
    i = _skip_ws(s, i)
    if i >= len(s):
        raise YamlMiniError("流式写法提前结束: %r" % s)
    ch = s[i]
    if ch == "{":
        return _flow_map(s, i)
    if ch == "[":
        return _flow_seq(s, i)
    if ch in ("'", '"'):
        return _read_quoted(s, i)
    j = i
    while j < len(s) and s[j] not in ",}]":
        j += 1
    return _typed(s[i:j].strip()), j


def _flow_map(s: str, i: int):
    out = {}
    i += 1
    while True:
        i = _skip_ws(s, i)
        if i >= len(s):
            raise YamlMiniError("流式映射未闭合: %r" % s)
        if s[i] == "}":
            return out, i + 1
        if s[i] in ("'", '"'):
            key, i = _read_quoted(s, i)
        else:
            j = i
            while j < len(s) and s[j] not in ":,}":
                j += 1
            key = s[i:j].strip()
            i = j
        i = _skip_ws(s, i)
        if i < len(s) and s[i] == ":":
            i += 1
            val, i = _flow_value(s, i)
        else:
            val = None
        out[key] = val
        i = _skip_ws(s, i)
        if i < len(s) and s[i] == ",":
            i += 1
            continue
        if i < len(s) and s[i] == "}":
            return out, i + 1
        raise YamlMiniError("流式映射语法错误: %r" % s)


def _flow_seq(s: str, i: int):
    out = []
    i += 1
    while True:
        i = _skip_ws(s, i)
        if i >= len(s):
            raise YamlMiniError("流式序列未闭合: %r" % s)
        if s[i] == "]":
            return out, i + 1
        val, i = _flow_value(s, i)
        out.append(val)
        i = _skip_ws(s, i)
        if i < len(s) and s[i] == ",":
            i += 1
            continue
        if i < len(s) and s[i] == "]":
            return out, i + 1
        raise YamlMiniError("流式序列语法错误: %r" % s)


# --------------------------------------------------------------------------- #
# 块结构
# --------------------------------------------------------------------------- #
def _split_key(text: str):
    """在首个「冒号 + 空白/行尾」处切出 key 与值。"""
    quote = None
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"':
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == ":" and (i + 1 == len(text) or text[i + 1] in " \t"):
            key_raw = text[:i].strip()
            if key_raw.startswith(('"', "'")):
                key = _parse_scalar(key_raw)
            else:
                key = key_raw
            return key, text[i + 1 :].strip()
        i += 1
    raise YamlMiniError("不是映射行: %r" % text)


def _parse_block(lines: list, i: int, indent: int):
    text = lines[i][1]
    if text == "-" or text.startswith("- "):
        return _parse_seq(lines, i, indent)
    return _parse_map(lines, i, indent)


def _is_seq_line(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _parse_seq(lines: list, i: int, indent: int):
    out = []
    while i < len(lines):
        line_indent, text = lines[i]
        if line_indent != indent or not _is_seq_line(text):
            break
        content = text[1:]
        stripped = content.lstrip()
        item_indent = indent + 1 + (len(content) - len(stripped))
        if not stripped:
            i += 1
            if i < len(lines) and lines[i][0] > indent:
                val, i = _parse_block(lines, i, lines[i][0])
            else:
                val = None
            out.append(val)
            continue

        # 把 "- xxx" 归一成缩进为 item_indent 的一行，交给映射/标量解析
        lines[i] = [item_indent, stripped]
        if stripped[0] not in "[{" and not stripped.startswith(('"', "'")) and _looks_like_mapping(stripped):
            try:
                val, i = _parse_map(lines, i, item_indent)
            except YamlMiniError:
                val, i = _parse_scalar(stripped), i + 1
        else:
            val, i = _parse_scalar(stripped), i + 1
        out.append(val)
    return out, i


def _looks_like_mapping(text: str) -> bool:
    try:
        _split_key(text)
        return True
    except YamlMiniError:
        return False


def _parse_map(lines: list, i: int, indent: int):
    out = {}
    while i < len(lines):
        line_indent, text = lines[i]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise YamlMiniError("意外缩进: %r" % text)
        if _is_seq_line(text):
            break
        key, rest = _split_key(text)
        if rest == "":
            i += 1
            if i < len(lines) and lines[i][0] > indent:
                out[key], i = _parse_block(lines, i, lines[i][0])
            elif i < len(lines) and lines[i][0] == indent and _is_seq_line(lines[i][1]):
                out[key], i = _parse_seq(lines, i, indent)
            else:
                out[key] = None
            continue
        if rest[0] in "|>":
            i += 1
            buf = []
            while i < len(lines) and lines[i][0] > indent:
                buf.append(lines[i][1])
                i += 1
            out[key] = ("\n" if rest[0] == "|" else " ").join(buf)
            continue
        out[key] = _parse_scalar(rest)
        i += 1
    return out, i


def loads(text: str):
    """解析 YAML 子集文本。"""
    lines = _prepare(text)
    if not lines:
        return None
    value, i = _parse_block(lines, 0, lines[0][0])
    if i < len(lines):
        raise YamlMiniError("多余内容（第 %d 行起）: %r" % (i + 1, lines[i][1]))
    return value


# --------------------------------------------------------------------------- #
# 输出
# --------------------------------------------------------------------------- #
_SAFE_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")
_PLAIN_VALUE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")


def _scalar(value) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    # 无特殊字符的纯 ASCII 单词直接裸写，读起来更接近手写配置
    if (
        _PLAIN_VALUE.match(text)
        and text not in _TRUES
        and text not in _FALSES
        and text not in _NULLS
        and not _INT_RE.match(text)
        and not _FLOAT_RE.match(text)
    ):
        return text
    return json.dumps(text, ensure_ascii=False)


def _emit(value, indent: int, out: list) -> None:
    pad = " " * indent
    if isinstance(value, dict):
        if not value:
            out.append(pad + "{}")
            return
        for k, v in value.items():
            key = str(k) if _SAFE_KEY.match(str(k)) else json.dumps(str(k), ensure_ascii=False)
            if isinstance(v, dict) and v:
                out.append("%s%s:" % (pad, key))
                _emit(v, indent + 2, out)
            elif isinstance(v, list) and v:
                out.append("%s%s:" % (pad, key))
                _emit(v, indent, out)
            elif isinstance(v, dict):
                out.append("%s%s: {}" % (pad, key))
            elif isinstance(v, list):
                out.append("%s%s: []" % (pad, key))
            else:
                out.append("%s%s: %s" % (pad, key, _scalar(v)))
        return
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item:
                first = True
                for k, v in item.items():
                    key = str(k) if _SAFE_KEY.match(str(k)) else json.dumps(str(k), ensure_ascii=False)
                    prefix = pad + "- " if first else pad + "  "
                    if isinstance(v, dict) and v:
                        out.append("%s%s:" % (prefix, key))
                        _emit(v, indent + 4, out)
                    elif isinstance(v, list) and v:
                        out.append("%s%s:" % (prefix, key))
                        _emit(v, indent + 2, out)
                    elif isinstance(v, dict):
                        out.append("%s%s: {}" % (prefix, key))
                    elif isinstance(v, list):
                        out.append("%s%s: []" % (prefix, key))
                    else:
                        out.append("%s%s: %s" % (prefix, key, _scalar(v)))
                    first = False
            elif isinstance(item, list) and item:
                out.append(pad + "-")
                _emit(item, indent + 2, out)
            else:
                out.append(pad + "- " + _scalar(item))
        return
    out.append(pad + _scalar(value))


def dumps(value, header: str = "") -> str:
    """把 Python 结构输出成 YAML 文本。"""
    out = []
    if header:
        out.extend(header.rstrip("\n").split("\n"))
    _emit(value, 0, out)
    return "\n".join(out) + "\n"
