"""
Metal Sample Grinding & Polishing Machine - Android Control app.

Android port of grinding_polishing_gui.py. Same three tabs (Manual
Control / Sample Run / Material Profiles), same STATUS,... protocol and
same CSV/JSON logging (via the unchanged machine_protocol / run_logger /
sample_logger / profile_store modules) -- only the transport changed,
from a USB-serial pyserial connection to a paired Bluetooth Classic (SPP)
connection to an HC-05/HC-06 module (see bluetooth_worker.py).

Logs and profiles.json are stored in the app's private data directory
(App.user_data_dir), which on Android is normally:
    /storage/emulated/0/Android/data/<package>/files/
Use a file manager app, or plug the phone into a PC over USB, to get the
CSV files off the phone.
"""

import os
import queue

from kivy.app import App
from kivy.clock import Clock
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.togglebutton import ToggleButton
from kivy.uix.textinput import TextInput
from kivy.uix.spinner import Spinner
from kivy.uix.tabbedpanel import TabbedPanel, TabbedPanelItem
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.widget import Widget
from kivy.graphics import Color, Line
from kivy.utils import platform

from machine_protocol import build_command
from run_logger import RunLogger
from sample_logger import SampleLogger
from profile_store import ProfileStore, STAGE_COUNT, STAGE_LABELS
from bluetooth_worker import BluetoothWorker, get_bonded_devices, request_bt_permissions


# ----------------------------------------------------------------------
# Small UI helpers (Popup-based stand-ins for tkinter's messagebox)
# ----------------------------------------------------------------------
def show_popup(title, message):
    content = BoxLayout(orientation="vertical", spacing=10, padding=10)
    content.add_widget(Label(text=message))
    btn = Button(text="OK", size_hint_y=None, height=48)
    popup = Popup(title=title, content=content, size_hint=(0.85, 0.4), auto_dismiss=True)
    btn.bind(on_release=popup.dismiss)
    content.add_widget(btn)
    popup.open()


def confirm_popup(title, message, on_yes):
    content = BoxLayout(orientation="vertical", spacing=10, padding=10)
    content.add_widget(Label(text=message))
    btns = BoxLayout(size_hint_y=None, height=48, spacing=10)
    popup = Popup(title=title, content=content, size_hint=(0.85, 0.45), auto_dismiss=False)

    def do_yes(_):
        popup.dismiss()
        on_yes()

    yes_btn = Button(text="Yes")
    no_btn = Button(text="Cancel")
    yes_btn.bind(on_release=do_yes)
    no_btn.bind(on_release=popup.dismiss)
    btns.add_widget(yes_btn)
    btns.add_widget(no_btn)
    content.add_widget(btns)
    popup.open()


# ----------------------------------------------------------------------
# Stage editor: 4-row (Grind 1-4 + Polish) table of Head/Main RPM,
# Force target, Duration -- shared by Sample Run and Material Profiles.
# ----------------------------------------------------------------------
class StageEditor(GridLayout):
    def __init__(self, **kwargs):
        super().__init__(cols=5, spacing=4, padding=4, size_hint_y=None, **kwargs)
        self.bind(minimum_height=self.setter("height"))

        for h in ["Stage", "Head RPM", "Main RPM", "Force (N)", "Duration (s)"]:
            self.add_widget(Label(text=h, bold=True, size_hint_y=None, height=32))

        self.rows = []
        for i in range(STAGE_COUNT):
            self.add_widget(Label(text=STAGE_LABELS[i], size_hint_y=None, height=44))
            head = TextInput(text="0", multiline=False, input_filter="int", size_hint_y=None, height=44)
            main = TextInput(text="0", multiline=False, input_filter="int", size_hint_y=None, height=44)
            force = TextInput(text="0", multiline=False, input_filter="float", size_hint_y=None, height=44)
            dur = TextInput(text="0", multiline=False, input_filter="int", size_hint_y=None, height=44)
            for w in (head, main, force, dur):
                self.add_widget(w)
            self.rows.append({"head": head, "main": main, "force": force, "dur": dur})

    def get_stages(self):
        stages = []
        for i, r in enumerate(self.rows):
            try:
                head = int(r["head"].text or "0")
                main = int(r["main"].text or "0")
                force = float(r["force"].text or "0")
                dur = int(r["dur"].text or "0")
            except ValueError:
                raise ValueError(f"{STAGE_LABELS[i]}: please enter valid numbers in every field.")
            if head < 0 or main < 0 or dur < 0 or force < 0:
                raise ValueError(f"{STAGE_LABELS[i]}: values cannot be negative.")
            stages.append({"head_rpm": head, "main_rpm": main, "force_target_n": force, "duration_s": dur})
        return stages

    def set_stages(self, stages):
        for i, stage in enumerate(stages):
            self.rows[i]["head"].text = str(stage["head_rpm"])
            self.rows[i]["main"].text = str(stage["main_rpm"])
            self.rows[i]["force"].text = str(stage["force_target_n"])
            self.rows[i]["dur"].text = str(stage["duration_s"])


# ----------------------------------------------------------------------
# Lightweight force-vs-time plot (no matplotlib -- keeps the APK small
# and avoids matplotlib's fragile Android build).
# ----------------------------------------------------------------------
class ForcePlot(Widget):
    def __init__(self, line_rgba=(0.12, 0.44, 0.91, 1), **kwargs):
        super().__init__(**kwargs)
        self.times, self.forces = [], []
        with self.canvas:
            Color(*line_rgba)
            self._line = Line(points=[], width=1.5)
        self.bind(pos=self._redraw, size=self._redraw)

    def set_data(self, times, forces):
        self.times, self.forces = times, forces
        self._redraw()

    def _redraw(self, *_args):
        if len(self.times) < 2:
            self._line.points = []
            return
        x0, y0 = self.pos
        w, h = self.size
        pad = 12
        tmin, tmax = min(self.times), max(self.times)
        fmin, fmax = min(self.forces), max(self.forces)
        if tmax == tmin:
            tmax = tmin + 1
        if fmax == fmin:
            fmax = fmin + 1
        pts = []
        for t, f in zip(self.times, self.forces):
            px = x0 + pad + (t - tmin) / (tmax - tmin) * (w - 2 * pad)
            py = y0 + pad + (f - fmin) / (fmax - fmin) * (h - 2 * pad)
            pts.extend([px, py])
        self._line.points = pts


def row(*widgets, height=44):
    b = BoxLayout(size_hint_y=None, height=height, spacing=6)
    for w in widgets:
        b.add_widget(w)
    return b


def section(title):
    box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=4, padding=(0, 4))
    box.add_widget(Label(text=title, bold=True, size_hint_y=None, height=28,
                          color=(0.7, 0.85, 1, 1)))
    box.bind(minimum_height=box.setter("height"))
    return box


# ----------------------------------------------------------------------
# Main app
# ----------------------------------------------------------------------
class MachineGUI(BoxLayout):
    def __init__(self, **kwargs):
        super().__init__(orientation="vertical", **kwargs)

        app = App.get_running_app()
        self.log_dir = os.path.join(app.user_data_dir, "logs")
        self.profiles_path = os.path.join(app.user_data_dir, "profiles.json")
        os.makedirs(self.log_dir, exist_ok=True)

        self.worker = None
        self.msg_queue = queue.Queue()
        self.log_target = None       # None / "manual" / "sample"
        self.is_running = False

        self.run_logger = RunLogger(self.log_dir)
        self.sample_logger = SampleLogger(self.log_dir)
        self.profile_store = ProfileStore(self.profiles_path)

        self.plot_times, self.plot_forces = [], []
        self.last_manual_run_path = None
        self.last_sample_datasheet_path = None

        self.sample_stages = None
        self.sample_stage_index = 0
        self.sample_stage_auto_stopped = False

        self._device_map = {}   # display name -> mac address
        self.mode_var = "AUTO"

        self._build_connection_bar()
        self._build_tabs()

        request_bt_permissions()
        Clock.schedule_interval(self._poll_queue, 0.1)

    # ------------------------------------------------------------------
    # CONNECTION BAR
    # ------------------------------------------------------------------
    def _build_connection_bar(self):
        bar = BoxLayout(size_hint_y=None, height=56, spacing=6, padding=6)
        self.device_spinner = Spinner(text="No devices", size_hint_x=0.45)
        bar.add_widget(self.device_spinner)
        bar.add_widget(Button(text="Refresh", size_hint_x=0.2, on_release=lambda *_: self._refresh_devices()))
        self.connect_btn = Button(text="Connect", size_hint_x=0.2)
        self.connect_btn.bind(on_release=lambda *_: self._toggle_connect())
        bar.add_widget(self.connect_btn)
        self.conn_status_label = Label(text="Not connected", color=(1, 0.4, 0.4, 1), size_hint_x=0.35)
        bar.add_widget(self.conn_status_label)
        self.add_widget(bar)
        self._refresh_devices()

    def _refresh_devices(self):
        devices = get_bonded_devices()
        self._device_map = {f"{name} ({addr})": addr for name, addr in devices}
        names = list(self._device_map.keys())
        if not names:
            self.device_spinner.values = []
            self.device_spinner.text = "No paired devices"
            return
        self.device_spinner.values = names
        self.device_spinner.text = names[0]

    def _toggle_connect(self):
        if self.worker is None:
            addr = self._device_map.get(self.device_spinner.text)
            if not addr:
                show_popup("No device selected", "Pair your HC-05/HC-06 in Android Bluetooth "
                                                   "settings first, then tap Refresh.")
                return
            self.worker = BluetoothWorker(addr, self.msg_queue)
            self.worker.start()
            self.connect_btn.text = "Disconnect"
        else:
            self.worker.stop()
            self.worker = None
            self.connect_btn.text = "Connect"
            self.conn_status_label.text = "Not connected"
            self.conn_status_label.color = (1, 0.4, 0.4, 1)

    def _send(self, command):
        if self.worker is None:
            show_popup("Not connected", "Connect to the machine first.")
            return
        self.worker.send(command)

    # ------------------------------------------------------------------
    # TABS
    # ------------------------------------------------------------------
    def _build_tabs(self):
        self.tabs = TabbedPanel(do_default_tab=False)
        self.add_widget(self.tabs)

        manual_item = TabbedPanelItem(text="Manual")
        manual_item.add_widget(self._build_manual_tab())
        self.tabs.add_widget(manual_item)
        self._manual_item = manual_item

        sample_item = TabbedPanelItem(text="Sample Run")
        sample_item.add_widget(self._build_sample_tab())
        self.tabs.add_widget(sample_item)
        self._sample_item = sample_item

        profiles_item = TabbedPanelItem(text="Profiles")
        profiles_item.add_widget(self._build_profiles_tab())
        self.tabs.add_widget(profiles_item)

        self.status_label = Label(text="Ready.", size_hint_y=None, height=28)
        self.add_widget(self.status_label)

    def _set_status(self, text):
        self.status_label.text = text

    # ------------------------------------------------------------------
    # MANUAL CONTROL TAB
    # ------------------------------------------------------------------
    def _build_manual_tab(self):
        scroll = ScrollView()
        col = BoxLayout(orientation="vertical", size_hint_y=None, spacing=8, padding=8)
        col.bind(minimum_height=col.setter("height"))

        # Mode selector
        mode_box = section("Mode")
        mode_row = BoxLayout(size_hint_y=None, height=44, spacing=4)
        self.mode_buttons = {}
        for label, value in [("Auto", "AUTO"), ("Manual", "MANUAL"), ("Head Only", "HEAD_ONLY")]:
            b = ToggleButton(text=label, group="mode", state="down" if value == "AUTO" else "normal")
            b.bind(on_press=lambda inst, v=value: self._on_mode_change(v))
            self.mode_buttons[value] = b
            mode_row.add_widget(b)
        mode_box.add_widget(mode_row)
        col.add_widget(mode_box)

        # Auto RPM
        self.head_rpm_input = TextInput(text="", multiline=False, input_filter="int")
        self.main_rpm_input = TextInput(text="", multiline=False, input_filter="int")
        self.auto_box = section("Auto Mode RPM")
        self.auto_box.add_widget(row(Label(text="Head RPM", size_hint_x=0.4), self.head_rpm_input))
        self.auto_box.add_widget(row(Label(text="Main RPM", size_hint_x=0.4), self.main_rpm_input))
        self.auto_box.add_widget(Button(text="Set Auto RPMs", size_hint_y=None, height=44,
                                         on_release=lambda *_: self._send_auto_rpms()))
        col.add_widget(self.auto_box)

        # Manual RPM
        self.manual_rpm_input = TextInput(text="", multiline=False, input_filter="int")
        self.manual_box = section("Manual Mode RPM")
        self.manual_box.add_widget(row(Label(text="Main RPM", size_hint_x=0.4), self.manual_rpm_input))
        self.manual_box.add_widget(Button(text="Set Manual RPM", size_hint_y=None, height=44,
                                           on_release=lambda *_: self._send_manual_rpm()))
        self.manual_box.height = 0
        self.manual_box.opacity = 0

        # Head-only RPM
        self.head_only_rpm_input = TextInput(text="", multiline=False, input_filter="int")
        self.head_only_box = section("Head Only Mode RPM")
        self.head_only_box.add_widget(row(Label(text="Head RPM", size_hint_x=0.4), self.head_only_rpm_input))
        self.head_only_box.add_widget(Button(text="Set Head Only RPM", size_hint_y=None, height=44,
                                              on_release=lambda *_: self._send_head_only_rpm()))
        self.head_only_box.height = 0
        self.head_only_box.opacity = 0

        col.add_widget(self.manual_box)
        col.add_widget(self.head_only_box)

        # Working time
        self.working_time_input = TextInput(text="0", multiline=False, input_filter="int")
        timer_box = section("Auto-Stop Timer (0 = none)")
        timer_box.add_widget(row(Label(text="Seconds", size_hint_x=0.4), self.working_time_input))
        timer_box.add_widget(Button(text="Set Working Time", size_hint_y=None, height=44,
                                     on_release=lambda *_: self._send_working_time()))
        col.add_widget(timer_box)

        # Run control
        run_box = section("Run Control")
        run_box.add_widget(Button(text="START", size_hint_y=None, height=48,
                                   background_color=(0.13, 0.6, 0.3, 1),
                                   on_release=lambda *_: self._manual_start()))
        run_box.add_widget(Button(text="STOP", size_hint_y=None, height=48,
                                   background_color=(0.7, 0.15, 0.15, 1),
                                   on_release=lambda *_: self._send("STOP")))
        run_box.add_widget(Button(text="Reset Settings", size_hint_y=None, height=44,
                                   on_release=lambda *_: self._send("RESET")))
        col.add_widget(run_box)

        # Live status
        live_box = section("Live Status")
        self.state_var = Label(text="--")
        self.mode_live_var = Label(text="--")
        self.head_live_var = Label(text="--")
        self.main_live_var = Label(text="--")
        self.force_live_var = Label(text="--")
        self.time_live_var = Label(text="--")
        live_box.add_widget(row(Label(text="State:"), self.state_var, Label(text="Mode:"), self.mode_live_var))
        live_box.add_widget(row(Label(text="Head RPM:"), self.head_live_var,
                                 Label(text="Main RPM:"), self.main_live_var))
        live_box.add_widget(row(Label(text="Force (N):"), self.force_live_var,
                                 Label(text="Elapsed (s):"), self.time_live_var))
        col.add_widget(live_box)

        # Plot
        plot_box = section("Applied Force vs Time (current run)")
        self.manual_plot = ForcePlot(size_hint_y=None, height=220)
        plot_box.add_widget(self.manual_plot)
        col.add_widget(plot_box)

        # Export
        export_box = section("Data File")
        export_box.add_widget(Label(text=f"Logs folder:\n{self.log_dir}", size_hint_y=None, height=44,
                                     font_size=11))
        col.add_widget(export_box)

        scroll.add_widget(col)
        return scroll

    def _on_mode_change(self, mode):
        self.mode_var = mode
        for box in (self.auto_box, self.manual_box, self.head_only_box):
            box.height = 0
            box.opacity = 0
        target = {"AUTO": self.auto_box, "MANUAL": self.manual_box, "HEAD_ONLY": self.head_only_box}[mode]
        target.opacity = 1
        target.height = target.minimum_height if hasattr(target, "minimum_height") else 140

    def _send_auto_rpms(self):
        head, main = self.head_rpm_input.text.strip(), self.main_rpm_input.text.strip()
        if not head.isdigit() or not main.isdigit():
            show_popup("Invalid input", "Enter whole numbers for both RPM fields.")
            return
        self._send("SET_MODE:AUTO")
        self._send(build_command("SET_HEAD_RPM", head))
        self._send(build_command("SET_MAIN_RPM", main))

    def _send_manual_rpm(self):
        main = self.manual_rpm_input.text.strip()
        if not main.isdigit():
            show_popup("Invalid input", "Enter a whole number RPM.")
            return
        self._send(build_command("SET_MANUAL_RPM", main))

    def _send_head_only_rpm(self):
        head = self.head_only_rpm_input.text.strip()
        if not head.isdigit():
            show_popup("Invalid input", "Enter a whole number RPM.")
            return
        self._send(build_command("SET_HEAD_ONLY_RPM", head))

    def _send_working_time(self):
        seconds = self.working_time_input.text.strip()
        if not seconds.isdigit():
            show_popup("Invalid input", "Enter a whole number of seconds (0 = no auto-stop).")
            return
        self._send(build_command("SET_TIME", seconds))

    def _manual_start(self):
        self.log_target = "manual"
        self._send("START")

    # ------------------------------------------------------------------
    # SAMPLE RUN TAB
    # ------------------------------------------------------------------
    def _build_sample_tab(self):
        scroll = ScrollView()
        col = BoxLayout(orientation="vertical", size_hint_y=None, spacing=8, padding=8)
        col.bind(minimum_height=col.setter("height"))

        top = BoxLayout(size_hint_y=None, height=44, spacing=6)
        self.sample_name_input = TextInput(text="Sample1", multiline=False)
        self.sample_material_label = Label(text="Custom", bold=True)
        top.add_widget(Label(text="Name:", size_hint_x=0.2))
        top.add_widget(self.sample_name_input)
        top.add_widget(Label(text="Material:", size_hint_x=0.2))
        top.add_widget(self.sample_material_label)
        col.add_widget(top)

        editor_box = section("4-Stage Plan (overrides a loaded Profile)")
        self.sample_editor = StageEditor()
        editor_box.add_widget(self.sample_editor)
        col.add_widget(editor_box)

        progress_box = section("Progress")
        self.sample_progress_label = Label(text="No sample in progress.", size_hint_y=None, height=40)
        progress_box.add_widget(self.sample_progress_label)
        self.sample_state_var = Label(text="--")
        self.sample_force_var = Label(text="--")
        self.sample_elapsed_var = Label(text="--")
        self.sample_remaining_var = Label(text="--")
        progress_box.add_widget(row(Label(text="State:"), self.sample_state_var,
                                     Label(text="Force (N):"), self.sample_force_var))
        progress_box.add_widget(row(Label(text="Elapsed (s):"), self.sample_elapsed_var,
                                     Label(text="Remaining (s):"), self.sample_remaining_var))
        col.add_widget(progress_box)

        btn_box = section("Actions")
        self.sample_start_btn = Button(text="Start Stage", size_hint_y=None, height=48,
                                        background_color=(0.13, 0.6, 0.3, 1))
        self.sample_start_btn.bind(on_release=lambda *_: self._sample_start_stage())
        btn_box.add_widget(self.sample_start_btn)
        btn_box.add_widget(Button(text="Stop Stage Now", size_hint_y=None, height=44,
                                   on_release=lambda *_: self._sample_stop_stage()))
        btn_box.add_widget(Button(text="Abort Sample", size_hint_y=None, height=44,
                                   background_color=(0.7, 0.15, 0.15, 1),
                                   on_release=lambda *_: self._sample_abort()))
        col.add_widget(btn_box)

        plot_box = section("Applied Force vs Time (current stage)")
        self.sample_plot = ForcePlot(line_rgba=(0.76, 0.25, 0.05, 1), size_hint_y=None, height=200)
        plot_box.add_widget(self.sample_plot)
        col.add_widget(plot_box)

        scroll.add_widget(col)
        return scroll

    def _sample_start_stage(self):
        if self.sample_stages is None:
            try:
                self.sample_stages = self.sample_editor.get_stages()
            except ValueError as exc:
                show_popup("Invalid stage settings", str(exc))
                return
            self.sample_stage_index = 0
            self.sample_logger.start_sample(self.sample_stages)

        stage = self.sample_stages[self.sample_stage_index]
        self.log_target = "sample"
        self.sample_stage_auto_stopped = False

        self._send("SET_MODE:AUTO")
        self._send(build_command("SET_HEAD_RPM", stage["head_rpm"]))
        self._send(build_command("SET_MAIN_RPM", stage["main_rpm"]))
        self._send("START")

        self.plot_times, self.plot_forces = [], []
        self._update_sample_progress_label()
        self.sample_start_btn.disabled = True

    def _sample_stop_stage(self):
        if self.log_target == "sample":
            self._send("STOP")

    def _sample_abort(self):
        if self.log_target == "sample" and self.is_running:
            self._send("STOP")
        self.sample_stages = None
        self.sample_stage_index = 0
        self.sample_material_label.text = "Custom"
        self.log_target = None
        self.sample_start_btn.disabled = False
        self.sample_progress_label.text = "Sample aborted. No datasheet was saved."
        self.sample_remaining_var.text = "--"

    def _update_sample_progress_label(self):
        stage = self.sample_stages[self.sample_stage_index]
        self.sample_progress_label.text = (
            f"Stage {self.sample_stage_index + 1}/{STAGE_COUNT} "
            f"({STAGE_LABELS[self.sample_stage_index]})  Head {stage['head_rpm']} RPM, "
            f"Main {stage['main_rpm']} RPM, Target {stage['force_target_n']} N, "
            f"Duration {stage['duration_s']}s"
        )

    # ------------------------------------------------------------------
    # MATERIAL PROFILES TAB
    # ------------------------------------------------------------------
    def _build_profiles_tab(self):
        root = BoxLayout(orientation="horizontal", padding=8, spacing=8)

        left = BoxLayout(orientation="vertical", size_hint_x=0.4, spacing=6)
        left.add_widget(Label(text="Saved Profiles", bold=True, size_hint_y=None, height=28))
        self.profile_list_layout = BoxLayout(orientation="vertical", size_hint_y=None, spacing=2)
        self.profile_list_layout.bind(minimum_height=self.profile_list_layout.setter("height"))
        list_scroll = ScrollView()
        list_scroll.add_widget(self.profile_list_layout)
        left.add_widget(list_scroll)

        self.selected_profile_name = None
        left.add_widget(Button(text="Load into Sample Run", size_hint_y=None, height=44,
                                on_release=lambda *_: self._load_profile_into_sample()))
        left.add_widget(Button(text="Delete Profile", size_hint_y=None, height=44,
                                on_release=lambda *_: self._delete_profile()))

        right = BoxLayout(orientation="vertical", size_hint_x=0.6, spacing=8)
        self.profile_name_input = TextInput(text="", multiline=False, size_hint_y=None, height=44)
        right.add_widget(row(Label(text="Name:", size_hint_x=0.3), self.profile_name_input))
        right_scroll = ScrollView()
        self.profile_editor = StageEditor()
        right_scroll.add_widget(self.profile_editor)
        right.add_widget(right_scroll)
        btns = BoxLayout(size_hint_y=None, height=44, spacing=6)
        btns.add_widget(Button(text="New / Clear", on_release=lambda *_: self._new_profile()))
        btns.add_widget(Button(text="Save Profile", on_release=lambda *_: self._save_profile()))
        right.add_widget(btns)

        root.add_widget(left)
        root.add_widget(right)
        self._refresh_profile_list()
        return root

    def _refresh_profile_list(self, select_name=None):
        self.profile_list_layout.clear_widgets()
        for name in self.profile_store.list_names():
            btn = ToggleButton(text=name, group="profiles", size_hint_y=None, height=40,
                                state="down" if name == select_name else "normal")
            btn.bind(on_press=lambda inst, n=name: self._on_profile_selected(n))
            self.profile_list_layout.add_widget(btn)
        if select_name:
            self.selected_profile_name = select_name

    def _on_profile_selected(self, name):
        self.selected_profile_name = name
        stages = self.profile_store.get(name)
        if stages:
            self.profile_name_input.text = name
            self.profile_editor.set_stages(stages)

    def _new_profile(self):
        self.selected_profile_name = None
        self.profile_name_input.text = ""
        self.profile_editor.set_stages([
            {"head_rpm": 0, "main_rpm": 0, "force_target_n": 0.0, "duration_s": 0}
            for _ in range(STAGE_COUNT)
        ])

    def _save_profile(self):
        name = self.profile_name_input.text.strip()
        if not name:
            show_popup("Name required", "Enter a profile/material name before saving.")
            return
        try:
            stages = self.profile_editor.get_stages()
        except ValueError as exc:
            show_popup("Invalid stage settings", str(exc))
            return
        self.profile_store.save(name, stages)
        self._refresh_profile_list(select_name=name)
        self._set_status(f"Profile '{name}' saved.")

    def _delete_profile(self):
        name = self.selected_profile_name
        if not name:
            show_popup("No selection", "Select a profile to delete first.")
            return

        def do_delete():
            self.profile_store.delete(name)
            self._refresh_profile_list()
            self._new_profile()

        confirm_popup("Delete profile", f"Delete profile '{name}'? This cannot be undone.", do_delete)

    def _sample_in_progress(self):
        return self.sample_stages is not None or self.sample_stage_index > 0

    def _load_profile_into_sample(self):
        name = self.selected_profile_name
        if not name:
            show_popup("No selection", "Select a profile to load first.")
            return
        if self._sample_in_progress():
            show_popup("Sample in progress",
                       "A sample is currently in progress on the Sample Run tab. "
                       "Abort it first before loading a different profile.")
            return
        stages = self.profile_store.get(name)
        if not stages:
            return
        self.sample_editor.set_stages(stages)
        self.sample_material_label.text = name
        self.sample_stages = None
        self.tabs.switch_to(self._sample_item)
        self._set_status(f"Loaded profile '{name}' into Sample Run. Tap Start Stage when ready.")

    # ------------------------------------------------------------------
    # QUEUE POLLING / LIVE UPDATE
    # ------------------------------------------------------------------
    def _poll_queue(self, _dt):
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "connected":
                    self.conn_status_label.text = f"Connected ({payload})"
                    self.conn_status_label.color = (0.3, 0.85, 0.4, 1)
                elif kind == "error":
                    self.conn_status_label.text = "Error"
                    self.conn_status_label.color = (1, 0.4, 0.4, 1)
                    show_popup("Bluetooth error", payload)
                elif kind == "status":
                    self._handle_status(payload)
        except queue.Empty:
            pass

    def _handle_status(self, s):
        was_running = self.is_running
        now_running = (s["state"] == "RUNNING")
        self.is_running = now_running

        if self.log_target == "sample":
            self._handle_sample_status(s, was_running, now_running)
        else:
            self._handle_manual_status(s, was_running, now_running)

    def _handle_manual_status(self, s, was_running, now_running):
        self.state_var.text = s["state"]
        self.mode_live_var.text = s["mode"]
        self.head_live_var.text = str(s["head_rpm"])
        self.main_live_var.text = str(s["main_rpm"])
        self.force_live_var.text = f'{s["force_n"]:.2f}'
        self.time_live_var.text = str(s["elapsed_s"])

        if self.log_target != "manual":
            return

        if now_running and not was_running:
            path = self.run_logger.start()
            self.plot_times, self.plot_forces = [], []
            self._set_status(f"Logging run to: {path}")

        if now_running:
            self.run_logger.log(s)
            self.plot_times.append(s["elapsed_s"])
            self.plot_forces.append(s["force_n"])
            self.manual_plot.set_data(self.plot_times, self.plot_forces)

        if was_running and not now_running:
            path = self.run_logger.current_path
            self.run_logger.close()
            if path:
                self.last_manual_run_path = path
                self._set_status(f"Run saved: {path}")
            self.log_target = None

    def _handle_sample_status(self, s, was_running, now_running):
        self.sample_state_var.text = s["state"]
        self.sample_force_var.text = f'{s["force_n"]:.2f}'
        self.sample_elapsed_var.text = str(s["elapsed_s"])

        if self.sample_stages is None:
            return
        stage = self.sample_stages[self.sample_stage_index]
        target_duration = stage["duration_s"]

        if now_running:
            remaining = max(0, target_duration - s["elapsed_s"]) if target_duration > 0 else "--"
            self.sample_remaining_var.text = str(remaining)

            self.sample_logger.log_row(self.sample_stage_index, s)
            self.plot_times.append(s["elapsed_s"])
            self.plot_forces.append(s["force_n"])
            self.sample_plot.set_data(self.plot_times, self.plot_forces)

            if (target_duration > 0 and s["elapsed_s"] >= target_duration
                    and not self.sample_stage_auto_stopped):
                self.sample_stage_auto_stopped = True
                self._send("STOP")

        if was_running and not now_running:
            self._finish_current_sample_stage(s)

    def _finish_current_sample_stage(self, s):
        actual_duration = s["elapsed_s"]
        finished_label = STAGE_LABELS[self.sample_stage_index]
        self.sample_logger.finish_stage(self.sample_stage_index, actual_duration)

        if self.sample_stage_index < STAGE_COUNT - 1:
            self.sample_stage_index += 1
            self._update_sample_progress_label()
            self.sample_remaining_var.text = "--"
            self.sample_start_btn.disabled = False
            self._set_status(f"{finished_label} finished. Tap Start Stage for "
                              f"{STAGE_LABELS[self.sample_stage_index]}.")
            self.log_target = None
        else:
            material = self.sample_material_label.text
            profile_name = None if material == "Custom" else material
            path = self.sample_logger.save(self.sample_name_input.text, material_profile_name=profile_name)
            self.last_sample_datasheet_path = path
            self._set_status(f"Sample datasheet saved: {path}")
            show_popup("Sample complete", f"All {STAGE_COUNT} stages finished.\nSaved to:\n{path}")

            self.sample_stages = None
            self.sample_stage_index = 0
            self.sample_start_btn.disabled = False
            self.log_target = None

    def on_stop(self):
        if self.run_logger.is_open:
            self.run_logger.close()
        if self.worker:
            self.worker.stop()


class MachineApp(App):
    title = "Grinding & Polishing Control"

    def build(self):
        self.root_widget = MachineGUI()
        return self.root_widget

    def on_stop(self):
        if hasattr(self, "root_widget"):
            self.root_widget.on_stop()


if __name__ == "__main__":
    MachineApp().run()
