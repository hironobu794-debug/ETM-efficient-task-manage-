import sys
import json
import os
import uuid
import frontmatter
from PySide6.QtWidgets import (QApplication, QMainWindow, QTreeView, QVBoxLayout, 
                             QWidget, QPushButton, QHBoxLayout, QInputDialog, QMessageBox, QToolTip, QLabel, QSpinBox, QHeaderView, QListWidget, QListWidgetItem, QStyledItemDelegate)
from PySide6.QtGui import QStandardItemModel, QStandardItem, QCursor, QPainter, QFont
from PySide6.QtCore import Qt, QPoint, QModelIndex, QTimer, QSize, QRect, QEvent

from reportlab.lib.pagesizes import letter
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from datetime import datetime

# 日本語フォントの登録
pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))
JAPANESE_FONT_NAME = "HeiseiKakuGo-W5"

# 進捗度を星で表示するデリゲート
class StarDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.star_size = 16
        self.star_icon_path = os.path.join(os.path.dirname(__file__), "star_icon.png") # 星アイコンのパス

    def paint(self, painter, option, index):
        if index.column() == 3: # Progressカラム
            progress = index.data(Qt.DisplayRole)
            if progress is None or not str(progress).isdigit():
                super().paint(painter, option, index) 
                return
            progress = int(progress)
            
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            
            # アイテムの領域内で中央揃えにする
            x_offset = option.rect.x() + (option.rect.width() - (5 * self.star_size)) / 2 # 中央寄せの計算
            y_offset = option.rect.y() + (option.rect.height() - self.star_size) / 2

            for i in range(5):
                star_rect = QRect(x_offset + i * self.star_size, y_offset, self.star_size, self.star_size)
                if i < progress:
                    painter.setBrush(Qt.yellow) # 塗られた星
                else:
                    painter.setBrush(Qt.NoBrush) # 塗られていない星
                painter.setPen(Qt.black) # 枠線
                # 本物の星アイコンがあれば、ここに描画ロジックを追加
                painter.drawRect(star_rect) # 仮に四角で星を表現
            painter.restore()
        else:
            super().paint(painter, option, index)

    def sizeHint(self, option, index):
        if index.column() == 3:
            return QSize(5 * self.star_size + 10, self.star_size + 4) # 5つの星+余白
        return super().sizeHint(option, index)
    
    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonPress and index.column() == 3: # Progressカラム
            x_pos = event.position().x() - option.rect.x()
            # 中央寄せを考慮したクリック位置の計算
            x_offset = (option.rect.width() - (5 * self.star_size)) / 2
            click_pos_in_stars = x_pos - x_offset
            
            star_num = int(click_pos_in_stars / self.star_size) + 1
            if 1 <= star_num <= 5:
                model.setData(index, star_num, Qt.EditRole)
                return True
        return super().editorEvent(event, model, option, index)


class FLTMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Efficient Task Management (ETM)")
        self.resize(1300, 800)

        self.timer = QTimer()
        self.timer.timeout.connect(self.update_timer)
        self.remaining_time = 0 
        self.total_session_time = 0 
        self.current_task_id = None
        self.is_paused = False
        self.inbox_items = [] # Inbox用リスト

        self.setup_ui()
        self.load_config()
        self.load_inbox()

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)

        # Left: Tree View with Columns
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        self.tree_view = QTreeView()
        self.model = QStandardItemModel()
        self.model.setHorizontalHeaderLabels(["Name", "Est (m)", "Act (m)", "Progress"])
        
        self.tree_view.setDragEnabled(True)
        self.tree_view.setAcceptDrops(True)
        self.tree_view.setDragDropMode(QTreeView.InternalMove)
        self.tree_view.setModel(self.model)
        self.tree_view.setMouseTracking(True)
        self.tree_view.entered.connect(self.on_item_entered)
        self.tree_view.clicked.connect(self.on_item_clicked)
        
        # 進捗度を星で表示・入力するためのデリゲートを設定
        self.star_delegate = StarDelegate(self.tree_view)
        self.tree_view.setItemDelegateForColumn(3, self.star_delegate)

        # カラムの幅調整 (初期は右寄せ、かつ手動リサイズ可能)
        header = self.tree_view.header()
        header.setSectionResizeMode(QHeaderView.Interactive) 
        header.setStretchLastSection(False)
        
        # 初期幅の設定
        self.tree_view.setColumnWidth(0, 600) 
        self.tree_view.setColumnWidth(1, 70)  
        self.tree_view.setColumnWidth(2, 70)  
        self.tree_view.setColumnWidth(3, 100)  

        # データ変更を検知
        self.model.dataChanged.connect(self.on_model_data_changed)
        self.model.rowsInserted.connect(self.save_config)
        self.model.rowsRemoved.connect(self.save_config)
        
        left_layout.addWidget(self.tree_view)
        
        btn_layout = QHBoxLayout()
        self.add_root_btn = QPushButton("Add Root")
        self.add_root_btn.clicked.connect(lambda: self.add_node(is_root=True))
        btn_layout.addWidget(self.add_root_btn)
        self.add_child_btn = QPushButton("Add Child")
        self.add_child_btn.clicked.connect(lambda: self.add_node(is_root=False))
        btn_layout.addWidget(self.add_child_btn)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.clicked.connect(self.delete_node)
        btn_layout.addWidget(self.delete_btn)
        left_layout.addLayout(btn_layout)
        main_layout.addWidget(left_widget, 3)

        # Right: Timer & Details
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        self.task_title_label = QLabel("Select a task")
        self.task_title_label.setStyleSheet("font-size: 18px; font-weight: bold;")
        right_layout.addWidget(self.task_title_label)

        # Timer Settings
        timer_set_layout = QHBoxLayout()
        timer_set_layout.addWidget(QLabel("Focus (m):"))
        self.focus_spin = QSpinBox()
        self.focus_spin.setRange(1, 120); self.focus_spin.setValue(25)
        timer_set_layout.addWidget(self.focus_spin)
        timer_set_layout.addWidget(QLabel("Break (m):"))
        self.break_spin = QSpinBox()
        self.break_spin.setRange(1, 60); self.break_spin.setValue(5)
        timer_set_layout.addWidget(self.break_spin)
        right_layout.addLayout(timer_set_layout)

        self.timer_label = QLabel("00:00")
        self.timer_label.setAlignment(Qt.AlignCenter)
        self.timer_label.setStyleSheet("font-size: 64px; font-family: monospace; color: #E74C3C;")
        right_layout.addWidget(self.timer_label)

        controls = QHBoxLayout()
        self.start_f_btn = QPushButton("Focus")
        self.start_f_btn.clicked.connect(self.start_focus)
        controls.addWidget(self.start_f_btn)
        self.pause_btn = QPushButton("Pause")
        self.pause_btn.clicked.connect(self.toggle_pause)
        controls.addWidget(self.pause_btn)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop_timer_with_dialog)
        controls.addWidget(self.stop_btn)
        right_layout.addLayout(controls)

        self.info_label = QLabel("Details will appear here")
        right_layout.addWidget(self.info_label)

        # Inbox
        inbox_layout = QVBoxLayout()
        inbox_layout.addWidget(QLabel("<h3>Inbox</h3>"))
        self.inbox_list = QListWidget()
        self.inbox_list.setDragDropMode(QListWidget.InternalMove)
        self.inbox_list.itemDoubleClicked.connect(self.move_inbox_item_to_tree)
        inbox_layout.addWidget(self.inbox_list)

        inbox_btn_layout = QHBoxLayout()
        self.add_inbox_btn = QPushButton("Add to Inbox")
        self.add_inbox_btn.clicked.connect(self.add_to_inbox)
        inbox_btn_layout.addWidget(self.add_inbox_btn)
        self.delete_inbox_btn = QPushButton("Delete from Inbox")
        self.delete_inbox_btn.clicked.connect(self.delete_inbox_item)
        inbox_btn_layout.addWidget(self.delete_inbox_btn)
        inbox_layout.addLayout(inbox_btn_layout)

        right_layout.addLayout(inbox_layout)

        # PDF Export
        pdf_btn = QPushButton("Export Report (PDF)")
        pdf_btn.clicked.connect(self.export_pdf_report)
        right_layout.addWidget(pdf_btn)
        
        right_layout.addStretch()
        main_layout.addWidget(right_widget, 1)

    def add_to_inbox(self):
        text, ok = QInputDialog.getText(self, "Add to Inbox", "Inbox Item Name:")
        if ok and text:
            self.inbox_items.append(text)
            self.save_inbox()
            self.load_inbox()

    def delete_inbox_item(self):
        selected_item = self.inbox_list.currentItem()
        if selected_item:
            row = self.inbox_list.currentRow()
            del self.inbox_items[row]
            self.save_inbox()
            self.load_inbox()

    def move_inbox_item_to_tree(self, item):
        text = item.text()
        reply = QMessageBox.question(self, "Move to Tree", f"Move \'{text}\' to main tree?",
                                   QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.add_node(is_root=True, node_name=text) 
            self.delete_inbox_item() 

    def load_inbox(self):
        self.inbox_list.clear()
        if os.path.exists("inbox_config.json"):
            with open("inbox_config.json", "r", encoding="utf-8") as f:
                try:
                    self.inbox_items = json.load(f)
                    for item_text in self.inbox_items:
                        self.inbox_list.addItem(item_text)
                except json.JSONDecodeError:
                    self.inbox_items = []
        else:
            self.inbox_items = []

    def save_inbox(self):
        with open("inbox_config.json", "w", encoding="utf-8") as f:
            json.dump(self.inbox_items, f, indent=4, ensure_ascii=False)

    def export_pdf_report(self):
        report_name, ok = QInputDialog.getText(self, "PDFレポート名", "レポートファイル名 (例: report_daily.pdf):")
        if not ok or not report_name:
            report_name = "report.pdf"
        elif not report_name.endswith(".pdf"):
            report_name += ".pdf"

        doc = SimpleDocTemplate(report_name, pagesize=letter)
        styles = getSampleStyleSheet()
        styles["Normal"].fontName = JAPANESE_FONT_NAME
        styles["h1"].fontName = JAPANESE_FONT_NAME
        styles["h2"].fontName = JAPANESE_FONT_NAME

        story = []

        story.append(Paragraph("タスクレポート - " + datetime.now().strftime("%Y年%m月%d日"), styles["h1"]))
        story.append(Spacer(1, 0.2 * 100))

        completed_tasks = self.get_completed_tasks(self.model.invisibleRootItem())

        if not completed_tasks:
            story.append(Paragraph("完了したタスクはありませんでした。", styles["Normal"]))
        else:
            total_actual_time = 0
            for task in completed_tasks:
                story.append(Paragraph(f"- <b>{task["name"]}</b> (実績: {task["actual"]}分, 進捗: {task["progress"]}段階)", styles["Normal"]))
                total_actual_time += task["actual"]
            story.append(Spacer(1, 0.2 * 100))
            story.append(Paragraph(f"<b>合計実績時間: {total_actual_time} 分</b>", styles["h2"]))

        try:
            doc.build(story)
            QMessageBox.information(self, "PDF出力", f"レポートを {report_name} に出力しました。")
        except Exception as e:
            QMessageBox.critical(self, "PDF出力エラー", f"PDF出力中にエラーが発生しました: {e}")

    def get_completed_tasks(self, parent_item):
        tasks = []
        for i in range(parent_item.rowCount()):
            name_item = parent_item.child(i, 0)
            node_id = name_item.data(Qt.UserRole)
            
            if node_id:
                filepath = os.path.join("notes", f"{node_id}.md")
                if os.path.exists(filepath):
                    post = frontmatter.load(filepath)
                    progress = int(post.metadata.get("progress", 1))
                    actual_time = int(post.metadata.get("actual", 0))
                    
                    if progress == 5:
                        tasks.append({"name": name_item.text(), "actual": actual_time, "progress": progress})

            if name_item.hasChildren():
                tasks.extend(self.get_completed_tasks(name_item))
        return tasks

    def on_item_clicked(self, index):
        if not index.isValid(): return
        row = index.row()
        parent = index.parent()
        name_index = self.model.index(row, 0, parent)
        item = self.model.itemFromIndex(name_index)
        self.current_task_id = item.data(Qt.UserRole)
        self.task_title_label.setText(item.text())
        self.update_info_display()

    def update_info_display(self):
        if not self.current_task_id: return
        filepath = os.path.join("notes", f"{self.current_task_id}.md")
        if os.path.exists(filepath):
            post = frontmatter.load(filepath)
            self.info_label.setText(f"Est: {post.metadata.get("estimated")} / Act: {post.metadata.get("actual")} / Prog: {post.metadata.get("progress")}")

    def on_model_data_changed(self, top_left, bottom_right, roles):
        if Qt.EditRole not in roles and Qt.DisplayRole not in roles: return
        index = top_left
        row = index.row()
        col = index.column()
        parent = index.parent()
        name_item = self.model.itemFromIndex(self.model.index(row, 0, parent))
        node_id = name_item.data(Qt.UserRole)
        new_val = index.data()
        filepath = os.path.join("notes", f"{node_id}.md")
        if os.path.exists(filepath):
            post = frontmatter.load(filepath)
            if col == 0: name_item.setText(str(new_val))
            elif col == 1: post.metadata["estimated"] = int(new_val) 
            elif col == 2: post.metadata["actual"] = int(new_val)   
            elif col == 3: post.metadata["progress"] = int(new_val) 
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))
        self.save_config() 

    def start_focus(self):
        if not self.current_task_id: return
        self.total_session_time = self.focus_spin.value() * 60
        self.remaining_time = self.total_session_time
        self.timer.start(1000)

    def toggle_pause(self):
        if self.is_paused:
            self.timer.start(1000); self.is_paused = False; self.pause_btn.setText("Pause")
        else:
            self.timer.stop(); self.is_paused = True; self.pause_btn.setText("Resume")

    def stop_timer_with_dialog(self):
        self.timer.stop()
        elapsed = (self.total_session_time - self.remaining_time) // 60
        if elapsed > 0 and self.current_task_id:
            if QMessageBox.question(self, "Save", f"Save {elapsed}m?", QMessageBox.Yes|QMessageBox.No) == QMessageBox.Yes:
                self.add_actual_time(self.current_task_id, elapsed)
        self.remaining_time = 0; self.update_timer_label()

    def update_timer(self):
        if self.remaining_time > 0:
            self.remaining_time -= 1; self.update_timer_label()
        else:
            self.timer.stop()
            if self.current_task_id: self.add_actual_time(self.current_task_id, self.total_session_time // 60)

    def update_timer_label(self):
        m, s = divmod(self.remaining_time, 60)
        self.timer_label.setText(f"{m:02}:{s:02}")

    def add_actual_time(self, node_id, minutes):
        filepath = os.path.join("notes", f"{node_id}.md")
        if os.path.exists(filepath):
            post = frontmatter.load(filepath)
            post.metadata["actual"] = int(post.metadata.get("actual", 0)) + minutes
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))
            self.load_config()

    def on_item_entered(self, index):
        if not index.isValid(): return
        row_index = self.model.index(index.row(), 0, index.parent())
        item = self.model.itemFromIndex(row_index)
        preview = self.get_markdown_preview(item.data(Qt.UserRole))
        QToolTip.showText(QCursor.pos(), preview, self.tree_view)

    def get_markdown_preview(self, node_id):
        filepath = os.path.join("notes", f"{node_id}.md")
        if os.path.exists(filepath):
            try:
                post = frontmatter.load(filepath)
                lines = post.content.strip().split("\n")
                return "\n".join(lines[:5]) + ("\n..." if len(lines)>5 else "")
            except: return "(Error)"
        return "(No file)"

    def add_node(self, is_root=False, node_name=None):
        if node_name is None:
            text, ok = QInputDialog.getText(self, "Add", "Name:")
        else:
            text, ok = node_name, True

        if ok and text:
            parent_index = QModelIndex() if is_root else self.tree_view.currentIndex()
            parent_item = self.model.itemFromIndex(parent_index) if parent_index.isValid() else self.model.invisibleRootItem()
            node_id = str(uuid.uuid4())
            name_item = QStandardItem(text); name_item.setData(node_id, Qt.UserRole)
            est_item = QStandardItem("25")
            act_item = QStandardItem("0")
            prog_item = QStandardItem("1")
            parent_item.appendRow([name_item, est_item, act_item, prog_item])
            self.create_markdown(node_id, text)
            if parent_index.isValid(): self.tree_view.setExpanded(parent_index, True)

    def delete_node(self):
        index = self.tree_view.currentIndex()
        if not index.isValid(): return
        row = index.row(); parent = index.parent()
        item = self.model.itemFromIndex(self.model.index(row, 0, parent))
        if QMessageBox.question(self, "Delete", f"Delete \'{item.text()}\'?", QMessageBox.Yes|QMessageBox.No) == QMessageBox.Yes:
            p_item = item.parent() if item.parent() else self.model.invisibleRootItem()
            p_item.removeRow(item.row())

    def create_markdown(self, node_id, title):
        os.makedirs("notes", exist_ok=True)
        filepath = os.path.join("notes", f"{node_id}.md")
        if not os.path.exists(filepath):
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(f"---\ntitle: {title}\nid: {node_id}\nestimated: 25\nactual: 0\nprogress: 1\nstatus: todo\n---\n\n# {title}\n")

    def load_config(self):
        self.model.blockSignals(True)
        self.model.removeRows(0, self.model.rowCount())
        if os.path.exists("tree_config.json") and os.path.getsize("tree_config.json") > 0:
            with open("tree_config.json", "r", encoding="utf-8") as f:
                try:
                    data = json.load(f)
                    self.import_nodes(data, self.model.invisibleRootItem())
                except: pass
        self.model.blockSignals(False)

    def import_nodes(self, nodes, parent_item):
        for node in nodes:
            node_id = node["id"]
            filepath = os.path.join("notes", f"{node_id}.md")
            est, act, prog = "25", "0", "1"
            if os.path.exists(filepath):
                p = frontmatter.load(filepath)
                est = str(p.metadata.get("estimated", "25"))
                act = str(p.metadata.get("actual", "0"))
                prog = str(p.metadata.get("progress", "1"))
            name_item = QStandardItem(node["text"]); name_item.setData(node_id, Qt.UserRole)
            est_item = QStandardItem(est); act_item = QStandardItem(act); prog_item = QStandardItem(prog)
            parent_item.appendRow([name_item, est_item, act_item, prog_item])
            if "children" in node: self.import_nodes(node["children"], name_item)

    def save_config(self, *args):
        data = self.export_nodes(self.model.invisibleRootItem())
        with open("tree_config.json", "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    def export_nodes(self, parent_item):
        nodes = []
        for i in range(parent_item.rowCount()):
            item = parent_item.child(i)
            node_data = {"text": item.text(), "id": item.data(Qt.UserRole)}
            if item.rowCount() > 0: node_data["children"] = self.export_nodes(item)
            nodes.append(node_data)
        return nodes

if __name__ == "__main__":
    os.chdir(r"C:\Cline_develop\task_manage")
    app = QApplication(sys.argv)
    window = FLTMainWindow()
    window.show()
    sys.exit(app.exec())
