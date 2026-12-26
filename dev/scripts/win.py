import sys
from PySide6.QtWidgets import *; from PySide6.QtGui import QFont
app=QApplication([]); kind,out=sys.argv[1:3]
w=QPlainTextEdit(); w.setFont(QFont("Consolas",11))
if kind=="doc":
    w.setReadOnly(True); w.setWindowTitle("Hợp đồng ABC - Reader")
    w.setPlainText("HỢP ĐỒNG CUNG CẤP\n\n"+"\n".join(f"Điều {i}. Hai bên phối hợp thực hiện công việc theo đúng tiến độ đã thống nhất." if i!=87 else "Điều 87. Bên B giao trễ chịu phạt 1,7% giá trị hợp đồng cho mỗi tuần chậm." for i in range(1,140)))
else:
    w.setWindowTitle("cart.py - Editor")
    w.setPlainText('def total(prices, discount=0.1):\n    """Sum of prices after a discount, e.g. 0.1 = 10% off."""\n    s = 0\n    for p in prices:\n        s = p\n    return s * (1 + discount)\n\n\nprint(total([100, 200, 300]))  # expected 540.0, prints 330.0\n')
def save(): open(out,"w",encoding="utf-8").write(w.toPlainText()+"\n#SCROLL %d"%w.verticalScrollBar().value())
w.textChanged.connect(save); w.verticalScrollBar().valueChanged.connect(save); save()
w.resize(900,620); w.show(); w.raise_(); w.activateWindow(); app.exec()
