"""UI Automation pattern actions for Windows background execution.

All functions run on `_Uia`'s dedicated MTA COM thread (`screen.py`) and fail
closed on password fields or cross-process targets.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

UIA_INVOKE_PATTERN = 10000
UIA_VALUE_PATTERN = 10002
UIA_EXPAND_COLLAPSE_PATTERN = 10005
UIA_SELECTION_ITEM_PATTERN = 10010
UIA_TOGGLE_PATTERN = 10015

EXPANDED_STATE = 1


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def _element_at(uia, hwnd: int, x: int, y: int):
    e = uia.ElementFromPoint(wintypes.POINT(int(x), int(y)))
    if not e:
        return None
    if e.CurrentIsPassword:
        return None
    target_pid = window_pid(hwnd)
    if target_pid and int(e.CurrentProcessId) != target_pid:
        return None
    return e


def invoke_at(uia, U, hwnd: int, x: int, y: int, expected_name: str = "") -> tuple[bool, str]:
    """Activate a control at (x, y) via UIA patterns without moving the cursor."""
    e = _element_at(uia, hwnd, x, y)
    if not e or not e.CurrentIsEnabled:
        return False, ""
    if expected_name:
        actual = " ".join((e.CurrentName or "").split()).casefold()
        want = " ".join(expected_name.split()).casefold()
        if actual and want and want not in actual and actual not in want:
            return False, ""
    try:
        if p := e.GetCurrentPattern(UIA_INVOKE_PATTERN):
            p.QueryInterface(U.IUIAutomationInvokePattern).Invoke()
            return True, "Invoke"
    except Exception:  # noqa: BLE001
        pass
    try:
        if p := e.GetCurrentPattern(UIA_TOGGLE_PATTERN):
            p.QueryInterface(U.IUIAutomationTogglePattern).Toggle()
            return True, "Toggle"
    except Exception:  # noqa: BLE001
        pass
    try:
        if p := e.GetCurrentPattern(UIA_SELECTION_ITEM_PATTERN):
            p.QueryInterface(U.IUIAutomationSelectionItemPattern).Select()
            return True, "Select"
    except Exception:  # noqa: BLE001
        pass
    try:
        if p := e.GetCurrentPattern(UIA_EXPAND_COLLAPSE_PATTERN):
            ec = p.QueryInterface(U.IUIAutomationExpandCollapsePattern)
            if int(ec.CurrentExpandCollapseState) == EXPANDED_STATE:
                ec.Collapse()
            else:
                ec.Expand()
            return True, "ExpandCollapse"
    except Exception:  # noqa: BLE001
        pass
    return False, ""


def focus_at(uia, hwnd: int, x: int, y: int) -> bool:
    """Focus a control at (x, y) via UIA SetFocus."""
    e = _element_at(uia, hwnd, x, y)
    if not e or not e.CurrentIsEnabled:
        return False
    try:
        e.SetFocus()
        return True
    except Exception:  # noqa: BLE001
        return False


def set_value_at(uia, U, hwnd: int, x: int, y: int, text: str) -> bool:
    """Write text into a non-password ValuePattern control without moving the cursor."""
    e = _element_at(uia, hwnd, x, y)
    if not e or not e.CurrentIsEnabled:
        return False
    try:
        p = e.GetCurrentPattern(UIA_VALUE_PATTERN)
        if not p:
            return False
        vp = p.QueryInterface(U.IUIAutomationValuePattern)
        if vp.CurrentIsReadOnly:
            return False
        vp.SetValue(text)
        return True
    except Exception:  # noqa: BLE001
        return False
