"""
Scheduler dialog – create, edit, enable/disable scheduled scan tasks.
"""

import uuid
import datetime
from PyQt5.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QPushButton, QDialogButtonBox, QGroupBox, QFormLayout,
    QLineEdit, QDoubleSpinBox, QCheckBox, QLabel, QDateTimeEdit,
    QMessageBox, QHeaderView, QAbstractItemView
)
from PyQt5.QtCore import Qt, QDateTime


class SchedulerDialog(QDialog):
    def __init__(self, config, scheduler, parent=None):
        super().__init__(parent)
        self.cfg = config
        self.scheduler = scheduler
        self.setWindowTitle("Programador de escaneos")
        self.setMinimumSize(680, 500)
        self._setup_ui()
        self._refresh_table()

    # ------------------------------------------------------------------ #
    # UI                                                                   #
    # ------------------------------------------------------------------ #

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # ── Job list ──────────────────────────────────────────────────
        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(
            ["ID", "Nombre", "Expresión cron", "Próxima ejecución",
             "Activo", "Disparador"])
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self._table)

        # ── Buttons ───────────────────────────────────────────────────
        btn_row = QHBoxLayout()
        self._del_btn = QPushButton("🗑 Eliminar seleccionado")
        self._del_btn.clicked.connect(self._delete_selected)
        btn_row.addWidget(self._del_btn)
        self._toggle_btn = QPushButton("⏸ Pausar/Reanudar")
        self._toggle_btn.clicked.connect(self._toggle_selected)
        btn_row.addWidget(self._toggle_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        # ── New task form ─────────────────────────────────────────────
        grp = QGroupBox("Nueva tarea")
        fl = QFormLayout(grp)

        self._name_edit = QLineEdit("Escaneo automático")
        fl.addRow("Nombre:", self._name_edit)

        cron_help = QLabel("Expresión cron (5 campos): minuto hora día mes díasemana\n"
                           "Ejemplos:  '0 8 * * *'  (cada día 08:00)  |  "
                           "'*/30 * * * *'  (cada 30 min)")
        cron_help.setStyleSheet("color:#888; font-size:10px;")
        self._cron_edit = QLineEdit("0 8 * * *")
        fl.addRow("Cron expr:", self._cron_edit)
        fl.addRow("", cron_help)

        self._freq_spin = QDoubleSpinBox()
        self._freq_spin.setRange(0.001, 6000)
        self._freq_spin.setDecimals(4)
        self._freq_spin.setSuffix(" MHz  (0 = usar freq. actual)")
        self._freq_spin.setValue(0)
        fl.addRow("Frecuencia:", self._freq_spin)

        self._min_az_spin = QDoubleSpinBox()
        self._min_az_spin.setRange(0, 359)
        self._min_az_spin.setSuffix("°")
        fl.addRow("Azimut mínimo:", self._min_az_spin)

        self._max_az_spin = QDoubleSpinBox()
        self._max_az_spin.setRange(1, 360)
        self._max_az_spin.setValue(360)
        self._max_az_spin.setSuffix("°")
        fl.addRow("Azimut máximo:", self._max_az_spin)

        add_btn = QPushButton("➕ Añadir tarea recurrente")
        add_btn.clicked.connect(self._add_cron_task)
        fl.addRow("", add_btn)

        # One-shot
        self._onetime_dt = QDateTimeEdit(QDateTime.currentDateTime().addSecs(60))
        self._onetime_dt.setCalendarPopup(True)
        fl.addRow("Una sola vez:", self._onetime_dt)
        onetime_btn = QPushButton("⏱ Programar única vez")
        onetime_btn.clicked.connect(self._add_onetime_task)
        fl.addRow("", onetime_btn)

        layout.addWidget(grp)

        # ── Close ─────────────────────────────────────────────────────
        close_btn = QPushButton("Cerrar")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignRight)

    # ------------------------------------------------------------------ #
    # Actions                                                              #
    # ------------------------------------------------------------------ #

    def _add_cron_task(self):
        name  = self._name_edit.text().strip() or "Tarea"
        cron  = self._cron_edit.text().strip()
        freq  = self._freq_spin.value() * 1e6
        min_az = self._min_az_spin.value()
        max_az = self._max_az_spin.value()
        task_id = str(uuid.uuid4())[:8]

        if not self.scheduler.add_cron_job(task_id, name, cron,
                                            min_az, max_az, freq):
            QMessageBox.warning(self, "Error",
                                "No se pudo añadir la tarea.\n"
                                "Verifica la expresión cron y que APScheduler esté instalado.")
            return

        # Save to config
        self.cfg.scheduler_tasks.append({
            "id": task_id, "name": name, "cron_expr": cron,
            "enabled": True, "frequency_hz": freq,
            "scan_min_az": min_az, "scan_max_az": max_az,
        })
        self.cfg.save()
        self._refresh_table()

    def _add_onetime_task(self):
        name   = self._name_edit.text().strip() or "Tarea única"
        freq   = self._freq_spin.value() * 1e6
        min_az = self._min_az_spin.value()
        max_az = self._max_az_spin.value()
        run_at = self._onetime_dt.dateTime().toPyDateTime()
        task_id = str(uuid.uuid4())[:8]

        if not self.scheduler.add_onetime_job(task_id, name, run_at,
                                               min_az, max_az, freq):
            QMessageBox.warning(self, "Error", "No se pudo programar la tarea.")
            return
        self._refresh_table()

    def _delete_selected(self):
        rows = set(idx.row() for idx in self._table.selectedIndexes())
        for row in sorted(rows, reverse=True):
            task_id = self._table.item(row, 0).text()
            self.scheduler.remove_job(task_id)
            self.cfg.scheduler_tasks = [
                t for t in self.cfg.scheduler_tasks if t.get("id") != task_id]
        self.cfg.save()
        self._refresh_table()

    def _toggle_selected(self):
        rows = set(idx.row() for idx in self._table.selectedIndexes())
        for row in rows:
            task_id = self._table.item(row, 0).text()
            # Simple toggle: check next_run
            jobs = {j["id"]: j for j in self.scheduler.get_jobs()}
            if task_id in jobs:
                # Try pause/resume based on next_run presence
                if jobs[task_id]["next_run"] == "N/A":
                    self.scheduler.resume_job(task_id)
                else:
                    self.scheduler.pause_job(task_id)
        self._refresh_table()

    def _refresh_table(self):
        jobs = {j["id"]: j for j in self.scheduler.get_jobs()}
        self._table.setRowCount(0)
        for job_id, job in jobs.items():
            row = self._table.rowCount()
            self._table.insertRow(row)
            self._table.setItem(row, 0, QTableWidgetItem(job_id))
            self._table.setItem(row, 1, QTableWidgetItem(job["name"]))
            cron_expr = next(
                (t["cron_expr"] for t in self.cfg.scheduler_tasks
                 if t["id"] == job_id), "")
            self._table.setItem(row, 2, QTableWidgetItem(cron_expr))
            self._table.setItem(row, 3, QTableWidgetItem(job["next_run"]))
            active = "✅" if job["next_run"] != "N/A" else "⏸"
            self._table.setItem(row, 4, QTableWidgetItem(active))
            self._table.setItem(row, 5, QTableWidgetItem(job["trigger"]))
