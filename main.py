import sys
import json
import os
import uuid
import frontmatter
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QTreeView, QVBoxLayout, 
    QWidget, QPushButton, QHBoxLayout, QInputDialog, 
    QMessageBox, QToolTip, QLabel, QSpinBox, QHeaderView, 
    QListWidget, QListWidgetItem, QStyledItemDelegate, QStyleOptionViewItem, 
    QTextEdit
)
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

    def paint(self, painter, option, index):
        if index.column() == 3: 
            progress = index.data(Qt.DisplayRole)
            if progress is None or not str(progress).isdigit():
                super().paint(painter, option, index) 
                return
            progress = int(progress)
            
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            
            x_offset = option.rect.x() + (option.rect.width() - (5 * self.star_size)) / 2 
            y_offset = option.rect.y() + (option.rect.height() - self.star_size) / 2

            for i in range(5):
                star_rect = QRect(int(x_offset + i * self.star_size), int(y_offset), int(self.star_size), int(self.star_size))
                if i < progress:
                    painter.setBrush(Qt.yellow) 
                else:
                    painter.setBrush(Qt.NoBrush) 
                painter.setPen(Qt.black) 
                painter.drawRect(star_rect) 
            painter.restore()
        else:
            super().paint(painter, option, index)

    def sizeHint(self, option, index):
        if index.column() == 3:
            return QSize(5 * self.star_size + 10, self.star_size + 4) 
        return super().sizeHint(option, index)
    
    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.MouseButtonPress and index.column() == 3: 
            x_pos = event.position().x() - option.rect.x()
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
        self.inbox_items = [] 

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
        
        self.star_delegate = StarDelegate(self.tree_view)
        self.tree_view.setItemDelegateForColumn(3, self.star_delegate)

        header = self.tree_view.header()
        header.setSectionResizeMode(QHeaderView.Interactive) 
        header.setStretchLastSection(False)
        
        self.tree_view.setColumnWidth(0, 600) 
        self.tree_view.setColumnWidth(1, 70)  
        self.tree_view.setColumnWidth(2, 70)  
        self.tree_view.setColumnWidth(3, 100)  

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

        # Right: Task Details
        right_panel_layout = QVBoxLayout()

        self.task_title_label = QLabel("Select a task")
        self.task_title_label.setStyleSheet("font-size: 18px; font-weight: bold;")
        right_panel_layout.addWidget(self.task_title_label)

        self.info_label = QLabel("Details will appear here")
        right_panel_layout.addWidget(self.info_label)

        self.markdown_editor = QTextEdit()
        self.markdown_editor.setPlaceholderText("Markdown形式でタスクの詳細を記述してください...")
        self.markdown_editor.textChanged.connect(self.save_markdown_content)
        right_panel_layout.addWidget(self.markdown_editor)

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
        right_panel_layout.addLayout(timer_set_layout)

        self.timer_label = QLabel("00:00")
        self.timer_label.setAlignment(Qt.AlignCenter)
        self.timer_label.setStyleSheet("font-size: 64px; font-family: monospace; color: #E74C3C;")
        right_panel_layout.addWidget(self.timer_label)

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
        right_panel_layout.addLayout(controls)

        # Inbox
        inbox_layout = QVBoxLayout()
        inbox_layout.addWidget(QLabel("<h3>Inbox</h3>"))
        self.inbox_list = QListWidget()
        self.inbox_list.setDragDropMode(QListWidget.InternalMove)
        self.inbox_list.itemDoubleClicked.connect(self.move_inbox_item_to_tree_item)
        inbox_layout.addWidget(self.inbox_list)

        inbox_btn_layout = QHBoxLayout()
        self.add_inbox_btn = QPushButton("Add to Inbox")
        self.add_inbox_btn.clicked.connect(self.add_to_inbox)
        inbox_btn_layout.addWidget(self.add_inbox_btn)
        self.delete_inbox_btn = QPushButton("Delete from Inbox")
        self.delete_inbox_btn.clicked.connect(self.delete_inbox_item)
        inbox_btn_layout.addWidget(self.delete_inbox_btn)
        inbox_layout.addLayout(inbox_btn_layout)
        right_panel_layout.addLayout(inbox_layout)

        pdf_btn = QPushButton("Export Report (PDF)")
        pdf_btn.clicked.connect(self.export_pdf_report)
        right_panel_layout.addWidget(pdf_btn)
        
        right_panel_layout.addStretch()
        main_layout.addLayout(right_panel_layout, 2)

    def on_item_clicked(self, index):
        if not index.isValid(): 
            self.current_task_id = None
            self.task_title_label.setText("Select a task")
            self.info_label.setText("Details will appear here")
            self.markdown_editor.clear()
            return
        
        row = index.row()
        parent = index.parent()
        name_index = self.model.index(row, 0, parent)
        item = self.model.itemFromIndex(name_index)
        self.current_task_id = item.data(Qt.UserRole)
        self.task_title_label.setText(item.text())
        self.load_markdown_content(self.current_task_id)
        self.update_info_display()

    def load_markdown_content(self, node_id):
        self.markdown_editor.blockSignals(True)
        filepath = os.path.join("notes", f"{node_id}.md")
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                post = frontmatter.load(f)
                self.markdown_editor.setText(post.content)
        else:
            self.markdown_editor.clear()
        self.markdown_editor.blockSignals(False)

    def save_markdown_content(self):
        if not self.current_task_id or self.markdown_editor.signalsBlocked():
            return
        
        filepath = os.path.join("notes", f"{self.current_task_id}.md")
        if os.path.exists(filepath):
            with open(filepath, "r", encoding="utf-8") as f:
                post = frontmatter.load(f)
        else:
            post = frontmatter.Post(content="", handler=frontmatter.YAMLHandler())
            post.metadata = {'title': self.task_title_label.text(), 'id': self.current_task_id, 'estimated': 25, 'actual': 0, 'progress': 1, 'status': 'todo'}

        post.content = self.markdown_editor.toPlainText()
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(frontmatter.dumps(post))
        
        self.update_info_display()

    def update_info_display(self):
        if not self.current_task_id: return
        filepath = os.path.join("notes", f"{self.current_task_id}.md")
        if os.path.exists(filepath):
            post = frontmatter.load(filepath)
            self.info_label.setText(f"Est: {post.metadata.get('estimated')} / Act: {post.metadata.get('actual')} / Prog: {post.metadata.get('progress')}")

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
            if col == 0: 
                name_item.setText(str(new_val))
                post.metadata["title"] = str(new_val)
            elif col == 1: post.metadata["estimated"] = int(new_val) if str(new_val).isdigit() else new_val
            elif col == 2: post.metadata["actual"] = int(new_val) if str(new_val).isdigit() else new_val
            elif col == 3: post.metadata["progress"] = int(new_val) if str(new_val).isdigit() else new_val
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(frontmatter.dumps(post))
        self.save_config() 

    def start_focus(self):
        if not self.current_task_id:
            QMessageBox.warning(self, "Warning", "Select a task first.")
            return
        self.total_session_time = self.focus_spin.value() * 60
        self.remaining_time = self.total_session_time
        self.timer.start(1000)

    def toggle_pause(self):
        if not self.timer.isActive() and not self.is_paused: return
        if self.is_paused:
            self.timer.start(1000); self.is_paused = False; self.pause_btn.setText("Pause")
        else:
            self.timer.stop(); self.is_paused = True; self.pause_btn.setText("Resume")

    def stop_timer_with_dialog(self):
        self.timer.stop()
        self.is_paused = False
        self.pause_btn.setText("Pause")
        elapsed = (self.total_session_time - self.remaining_time) // 60
        if elapsed > 0 and self.current_task_id:
            if QMessageBox.question(self, "Save Progress", f"Save {elapsed}m?", QMessageBox.Yes|QMessageBox.No) == QMessageBox.Yes:
                self.add_actual_time(self.current_task_id, elapsed)
        self.remaining_time = 0; self.update_timer_label()

    def update_timer(self):
        if self.remaining_time > 0:
            self.remaining_time -= 1; self.update_timer_label()
        else:
            self.timer.stop()
            if self.current_task_id:
                self.add_actual_time(self.current_task_id, self.total_session_time // 60)
            self.is_paused = False
            QMessageBox.information(self, "Done", "Focus session finished.")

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
            self.update_info_display()

    def on_item_entered(self, index):
        if not index.isValid(): 
            QToolTip.hideText()
            return
        row_index = self.model.index(index.row(), 0, index.parent())
        item = self.model.itemFromIndex(row_index)
        node_id = item.data(Qt.UserRole)
        if node_id:
            preview = self.get_markdown_preview(node_id)
            QToolTip.showText(QCursor.pos(), preview, self.tree_view)

    def get_markdown_preview(self, node_id):
        filepath = os.path.join("notes", f"{node_id}.md")
        if os.path.exists(filepath):
            try:
                post = frontmatter.load(filepath)
                content_lines = [line for line in post.content.strip().split("\n") if line.strip() and not line.strip().startswith("#")]
                preview = "\n".join(content_lines[:5])
                return preview + ("\n..." if len(content_lines) > 5 else "")
            except: return "(Error)"
        return "(No file)"

    def add_node(self, is_root=False, node_name=None):
        if node_name is None:
            text, ok = QInputDialog.getText(self, "Add Node", "Name:")
        else:
            text, ok = node_name, True

        if ok and text:
            parent_index = QModelIndex() if is_root else self.tree_view.currentIndex()
            parent_item = self.model.itemFromIndex(parent_index) if parent_index.isValid() else self.model.invisibleRootItem()
            node_id = str(uuid.uuid4())
            name_item = QStandardItem(text); name_item.setData(node_id, Qt.UserRole)
            name_item.setFlags(name_item.flags() | Qt.ItemIsEditable)
            est_item = QStandardItem("25"); est_item.setFlags(est_item.flags() | Qt.ItemIsEditable)
            act_item = QStandardItem("0"); act_item.setFlags(act_item.flags() | Qt.ItemIsEditable)
            prog_item = QStandardItem("1"); prog_item.setFlags(prog_item.flags() | Qt.ItemIsEditable)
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
                f.write(f"---\ntitle: {title}\nid: {node_id}\nestimated: 25\nactual: 0\nprogress: 1\nstatus: todo\n---\n\n# {title}\n\n目的:\n背景:\n結果:\n結論:\n今後のアクション:\n")

    def add_to_inbox(self):
        text, ok = QInputDialog.getText(self, "Add to Inbox", "Name:")
        if ok and text:
            self.inbox_items.append(text); self.save_inbox(); self.load_inbox()

    def delete_inbox_item(self):
        row = self.inbox_list.currentRow()
        if row >= 0:
            del self.inbox_items[row]; self.save_inbox(); self.load_inbox()

    def move_inbox_item_to_tree_item(self, item):
        self.add_node(is_root=True, node_name=item.text())
        self.delete_inbox_item()

    def load_inbox(self):
        self.inbox_list.clear()
        if os.path.exists("inbox_config.json"):
            with open("inbox_config.json", "r", encoding="utf-8") as f:
                try: self.inbox_items = json.load(f)
                except: self.inbox_items = []
            for it in self.inbox_items: self.inbox_list.addItem(it)

    def save_inbox(self):
        with open("inbox_config.json", "w", encoding="utf-8") as f:
            json.dump(self.inbox_items, f, indent=4, ensure_ascii=False)

    def export_pdf_report(self):
        name, ok = QInputDialog.getText(self, "Report Name", "File Name:", text="report.pdf")
        if not ok or not name: return
        if not name.endswith(".pdf"): name += ".pdf"
        doc = SimpleDocTemplate(name, pagesize=letter)
        styles = getSampleStyleSheet()
        styles["Normal"].fontName = JAPANESE_FONT_NAME
        styles["h1"].fontName = JAPANESE_FONT_NAME
        story = [Paragraph("Task Report", styles["h1"])]
        completed = self.get_completed_tasks(self.model.invisibleRootItem())
        for t in completed: story.append(Paragraph(f"- {t['name']} ({t['actual']}m)", styles["Normal"]))
        try:
            doc.build(story)
            QMessageBox.information(self, "PDF Export", f"Saved to {name}")
        except Exception as e: QMessageBox.critical(self, "Error", str(e))

    def get_completed_tasks(self, parent_item):
        tasks = []
        for i in range(parent_item.rowCount()):
            name_item = parent_item.child(i, 0)
            node_id = name_item.data(Qt.UserRole)
            if node_id:
                filepath = os.path.join("notes", f"{node_id}.md")
                if os.path.exists(filepath):
                    post = frontmatter.load(filepath)
                    if int(post.metadata.get("progress", 1)) == 5:
                        tasks.append({"name": name_item.text(), "actual": int(post.metadata.get("actual", 0))})
            if name_item.hasChildren(): tasks.extend(self.get_completed_tasks(name_item))
        return tasks

    def load_config(self):
        self.model.blockSignals(True); self.model.removeRows(0, self.model.rowCount())
        if os.path.exists("tree_config.json") and os.path.getsize("tree_config.json") > 0:
            with open("tree_config.json", "r", encoding="utf-8") as f:
                try: self.import_nodes(json.load(f), self.model.invisibleRootItem())
                except: pass
        self.model.blockSignals(False)

    def import_nodes(self, nodes, parent_item):
        for node in nodes:
            node_id = node["id"]
            filepath = os.path.join("notes", f"{node_id}.md")
            est, act, prog = "25", "0", "1"
            if os.path.exists(filepath):
                p = frontmatter.load(filepath)
                est, act, prog = str(p.metadata.get("estimated", "25")), str(p.metadata.get("actual", "0")), str(p.metadata.get("progress", "1"))
            name_item = QStandardItem(node["text"]); name_item.setData(node_id, Qt.UserRole)
            name_item.setFlags(name_item.flags() | Qt.ItemIsEditable)
            items = [name_item, QStandardItem(est), QStandardItem(act), QStandardItem(prog)]
            for it in items[1:]: it.setFlags(it.flags() | Qt.ItemIsEditable)
            parent_item.appendRow(items)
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
