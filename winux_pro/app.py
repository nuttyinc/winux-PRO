"""Winux Pro desktop application."""

from pathlib import Path
from shutil import which
import subprocess
from threading import Thread

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

from . import core, next_engine

CSS = """
window, dialog { background: #10161e; color: #f0f5f4; }
headerbar { background: #131c25; color: #f0f5f4; border-bottom: 1px solid #283842; }
.sidebar { background: #131c25; border-right: 1px solid #283842; padding: 23px 12px; }
.brand { font-size: 23px; font-weight: 800; color: #c4f6e4; padding: 0 9px; }
.section-label { font-size: 11px; font-weight: 700; color: #a4b7bf; padding: 0 10px; }
button.nav { min-height: 35px; margin: 1px 0; background: transparent; border-color: transparent;
             box-shadow: none; padding: 3px 9px; }
button.nav:hover { background: #21313a; }
button.nav.active { background: #213c3c; border-color: #315956; color: #baf7dd; }
.top { padding: 12px 24px; border-bottom: 1px solid #273644; }
.page { padding: 26px; }
.title { font-size: 35px; font-weight: 800; }
.subtitle { font-size: 17px; font-weight: 750; }
.muted { color: #b2c1c9; }
.panel { background: #17232e; padding: 17px; border-radius: 16px; border: 1px solid #2a3a46; }
.hero { background: linear-gradient(135deg, #213e3d, #192d35); border-color: #365b55; padding: 24px; }
button, entry, dropdown > button { border-radius: 8px; }
button { background: #22323e; color: #eef5f3; border: 1px solid #354a58; box-shadow: none; }
button:hover { background: #2c4250; }
button.suggested-action { background: #a9ebd4; color: #10251f; border-color: #a9ebd4; font-weight: 700; }
button.suggested-action:hover { background: #cbf8e9; }
button:disabled { opacity: 0.55; }
button:focus-visible, entry:focus-visible { outline: 2px solid #a9ebd4; outline-offset: 1px; }
.status { padding: 8px 24px; background: #131c25; border-top: 1px solid #283842; }
.engine-status { font-size: 12px; color: #b1edda; }
"""


def box(vertical=True, spacing=12):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                   spacing=spacing)


def label(text, style=None):
    widget = Gtk.Label(label=text, xalign=0, wrap=True)
    widget.set_max_width_chars(68)
    if style:
        widget.add_css_class(style)
    return widget


def button(text, callback, style=None):
    widget = Gtk.Button(label=text)
    if style:
        widget.add_css_class(style)
    widget.connect("clicked", lambda _widget: callback())
    return widget


def actions(*widgets):
    flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=8, row_spacing=4)
    flow.set_max_children_per_line(4)
    flow.set_halign(Gtk.Align.START)
    for widget in widgets:
        flow.append(widget)
    return flow


def panel(title, detail=None):
    row = box(spacing=9)
    row.add_css_class("panel")
    row.append(label(title, "subtitle"))
    if detail:
        row.append(label(detail, "muted"))
    return row


def dropdown(values, selected):
    selector = Gtk.DropDown.new_from_strings(list(values.values()))
    selector.set_selected(list(values).index(selected))
    return selector


class Winux(Gtk.Application):
    def __init__(self, smoke=False):
        super().__init__(application_id="com.nuttyinc.WinuxPro", flags=Gio.ApplicationFlags.NON_UNIQUE if smoke else Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.smoke = smoke
        self.page = "Workspace" if next_engine.executable() else "Library"
        self.bottle = None
        self.jobs = set()
        self.next_prefixes = None
        self.next_error = None

    def do_activate(self):
        if self.get_active_window():
            self.get_active_window().present()
            return

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window = Gtk.ApplicationWindow(application=self, title="Winux Pro")
        self.window.set_titlebar(Gtk.HeaderBar(title_widget=Gtk.Label(label="Winux Pro")))
        self.window.set_default_size(1100, 750)
        self.window.set_size_request(680, 470)
        root = box(False, 0)
        self.window.set_child(root)

        sidebar = box(spacing=5)
        sidebar.add_css_class("sidebar")
        sidebar.set_size_request(168, -1)
        root.append(sidebar)
        wordmark = label("winux pro", "brand")
        wordmark.set_margin_bottom(20)
        sidebar.append(wordmark)
        sidebar.append(label("MANAGE", "section-label"))
        self.nav = {}
        navigation = {
            "Workspace": "view-grid-symbolic", "Library": "folder-symbolic",
            "Runners": "system-run-symbolic", "Optimize": "preferences-system-symbolic",
            "Recharge": "view-refresh-symbolic",
        }
        for name, icon in navigation.items():
            widget = button(name, lambda name=name: self.open(name), "nav")
            widget.update_property([Gtk.AccessibleProperty.LABEL], [name])
            child = box(False, 9)
            child.append(Gtk.Image.new_from_icon_name(icon))
            child.append(label(name))
            widget.set_child(child)
            sidebar.append(widget)
            self.nav[name] = widget

        main = box(spacing=0)
        main.set_hexpand(True)
        root.append(main)
        top = box(False)
        top.add_css_class("top")
        main.append(top)
        self.location = label("Library")
        self.location.set_hexpand(True)
        top.append(self.location)
        self.new_button = button("New bottle", self.new_bottle_action, "suggested-action")
        top.append(self.new_button)
        new_action = Gio.SimpleAction.new("new-bottle", None)
        new_action.connect("activate", lambda *_: self.new_bottle_action())
        self.add_action(new_action)
        self.set_accels_for_action("app.new-bottle", ["<Primary>n"])

        self.scroll = Gtk.ScrolledWindow(vexpand=True)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main.append(self.scroll)
        bar = box(False, 8)
        bar.add_css_class("status")
        self.spinner = Gtk.Spinner()
        self.status = label("Ready", "muted")
        bar.append(self.spinner)
        bar.append(self.status)
        main.append(bar)
        self.render()
        self.window.present()
        if self.smoke:
            GLib.idle_add(self.smoke_test)
        elif self.page == "Workspace":
            self.refresh_next()

    def smoke_test(self):
        for page in ("Workspace", "Runners", "Optimize", "Recharge", "Library"):
            self.open(page)
        self.quit()
        return GLib.SOURCE_REMOVE

    def open(self, page, bottle=None):
        self.page, self.bottle = page, bottle
        self.render()
        self.scroll.get_vadjustment().set_value(0)
        if page == "Workspace" and self.next_prefixes is None and not self.next_error and not self.smoke:
            if next_engine.executable() and "next" not in self.jobs:
                self.refresh_next()

    def new_bottle_action(self):
        if self.page in {"Workspace", "Next bottle"}:
            if next_engine.executable() and "next" not in self.jobs:
                self.next_form()
        else:
            self.bottle_form()

    def render(self):
        active = {"Bottle": "Library", "Next bottle": "Workspace"}.get(self.page, self.page)
        for name, widget in self.nav.items():
            widget.remove_css_class("active")
            if name == active:
                widget.add_css_class("active")
        name = self.bottle.name if self.page == "Next bottle" else self.bottle["name"] if self.bottle else None
        self.location.set_text(f"{active}  /  {name}" if name else active)
        self.new_button.set_sensitive(active != "Workspace" or
                                      (bool(next_engine.executable()) and "next" not in self.jobs))
        body = box(spacing=15)
        body.add_css_class("page")
        self.scroll.set_child(body)
        try:
            view = {"Library": self.library, "Bottle": self.details, "Runners": self.runners,
                    "Optimize": self.optimize, "Recharge": self.recharge, "Workspace": self.workspace,
                    "Next bottle": self.next_details}[self.page]
            view(body)
        except (OSError, ValueError, RuntimeError) as error:
            body.append(panel("Couldn’t load this view", str(error)))

    def intro(self, body, title, detail):
        body.append(label(title, "title"))
        body.append(label(detail, "muted"))

    def library(self, body):
        self.intro(body, "Bottle library", "Manage classic Wine prefixes, program shortcuts, and snapshots.")
        bottles = core.list_bottles()
        if not bottles:
            hero = panel("Create your first bottle",
                         "Start with a fresh Windows environment or bring over an existing Wine prefix.")
            hero.add_css_class("hero")
            hero.append(actions(button("Create a bottle", self.bottle_form, "suggested-action"),
                                button("Import a prefix", self.import_prefix)))
            body.append(hero)
        else:
            body.append(actions(button("Import a prefix", self.import_prefix)))
        for bottle in bottles:
            row = panel(bottle["name"], f'{bottle["runner"]}  ·  {core.PROFILES[bottle["profile"]]}')
            row.append(actions(button("Open bottle", lambda bottle=bottle: self.open("Bottle", bottle))))
            body.append(row)

    def workspace(self, body):
        self.intro(body, "Windows workspace", "Create and manage bottles with Bottles Next.")
        if not next_engine.executable():
            empty = panel("Install the Bottles Next engine",
                          "The Winux Pro Linux bundle includes the engine and its matching WineBridge.")
            empty.add_css_class("hero")
            empty.append(actions(button("Open downloads", lambda: self.open_uri(
                "https://github.com/nuttyinc/winux-PRO/releases"), "suggested-action"),
                button("Browse classic bottles", lambda: self.open("Library"))))
            body.append(empty)
            return

        hero = panel("Nutty Redux Pro 1.0", f"Bottles Next · {core.REDUX_BASE} · x86_64 Linux")
        hero.add_css_class("hero")
        hero.append(actions(button("Create Next bottle", self.next_form, "suggested-action"),
                            button("Refresh", self.refresh_next)))
        body.append(hero)
        if self.next_error:
            body.append(panel("Engine unavailable", self.next_error))
        elif self.next_prefixes is None:
            body.append(label("Loading bottles…", "muted"))
        elif not self.next_prefixes:
            body.append(panel("No bottles yet", "Creating your first bottle downloads the Soda runtime once."))
        else:
            search = Gtk.SearchEntry(placeholder_text="Search bottles")
            body.append(search)
            results = box(spacing=10)
            body.append(results)

            def update(widget):
                while results.get_first_child():
                    results.remove(results.get_first_child())
                query = widget.get_text().strip().casefold()
                visible = [item for item in self.next_prefixes if query in item.name.casefold()]
                if not visible:
                    results.append(label("No matching bottles", "muted"))
                for prefix in visible:
                    row = panel(prefix.name, f"{prefix.storage} storage  ·  Nutty Redux Pro {prefix.runner}")
                    row.append(actions(button("Open bottle", lambda item=prefix: self.open("Next bottle", item))))
                    results.append(row)

            search.connect("search-changed", update)
            update(search)

    def refresh_next(self):
        def complete(result, error):
            self.next_error = str(error) if error else None
            if error is None:
                self.next_prefixes = result

        self.work("next", "Loading Bottles Next workspace…", next_engine.list_prefixes, complete=complete)

    def next_form(self):
        self.prompt("Create a Next bottle", "First use downloads the verified Nutty Redux Pro runtime.",
                    [("Bottle name", "")], lambda name: self.next_work(
                        "Preparing Nutty Redux Pro and creating the bottle…", lambda: next_engine.create(name),
                        reload=True))

    def next_details(self, body):
        prefix = self.bottle
        self.intro(body, prefix.name, f"Bottles Next  ·  Nutty Redux Pro {prefix.runner}")
        body.append(actions(button("Run .exe or .msi", lambda: self.choose(
            "Select a Windows program", False, lambda path: self.next_work(
                "Starting the Windows program…", lambda: next_engine.launch(prefix.id, path))),
            "suggested-action"),
            button("Stop session", lambda: self.next_work("Stopping Wine…",
                lambda: next_engine.manage(prefix.id, "stop") or "Wine session stopped")),
            button("Back to workspace", lambda: self.open("Workspace"))))

        runtime = panel("Runtime settings", "Inspect configuration and manage compatibility per bottle.")
        runtime.append(actions(
            button("Prefix details", lambda: self.next_report(prefix, "Prefix details", "show")),
            button("Running processes", lambda: self.next_report(prefix, "Running processes", "processes")),
            button("Environment", lambda: self.next_report(prefix, "Environment", "env", "list")),
            button("Set variable", lambda: self.prompt("Set environment variable", "Applies to this bottle.",
                [("Variable name", ""), ("Value", "")], lambda key, value: self.next_work(
                    "Updating environment…", lambda: next_engine.set_environment(prefix.id, key, value)))),
            button("Remove variable", lambda: self.prompt("Remove environment variable", "Applies to this bottle.",
                [("Variable name", "")], lambda key: self.next_work(
                    "Updating environment…", lambda: next_engine.set_environment(prefix.id, key)))),
            button("DLL overrides", lambda: self.next_report(prefix, "DLL overrides", "dll-overrides", "list")),
        ))
        body.append(runtime)

        tuning = panel("Performance tools", "Install MangoHud or Gamescope from your distribution to use their wrappers.")
        for name, command in (("MangoHud", "mangohud"), ("Gamescope", "gamescope")):
            controls = actions(
                button(f"Enable {name}", lambda command=command, name=name: self.next_work(
                    f"Enabling {name}…", lambda: next_engine.manage(prefix.id, "wrappers", command, "enable")
                    and f"{name} enabled")),
                button(f"Disable {name}", lambda command=command, name=name: self.next_work(
                    f"Disabling {name}…", lambda: next_engine.manage(prefix.id, "wrappers", command, "disable")
                    and f"{name} disabled")))
            tuning.append(controls)
        body.append(tuning)
        body.append(actions(button("Delete bottle", lambda: self.confirm(
            f"Delete {prefix.name}?", "This permanently removes the Next prefix and its files.",
            lambda: self.next_work("Deleting bottle…", lambda: next_engine.remove(prefix.id), reload=True)))))

    def next_work(self, status, operation, reload=False, report=None):
        def task():
            result = operation()
            if reload:
                return result, next_engine.list_prefixes()
            return result

        def done(result, error):
            if not error and reload:
                _, self.next_prefixes = result
                self.next_error = None
                if self.page in {"Next bottle", "Workspace"}:
                    self.open("Workspace")
            if not error and report and self.window.get_visible():
                self.text_report(report, result.strip() or "No entries.")

        self.work("next", status, task, complete=done)

    def next_report(self, prefix, title, *command):
        self.next_work(f"Loading {title.lower()}…", lambda: next_engine.manage(prefix.id, *command),
                       report=title)

    def details(self, body):
        path = core.bottle_path(self.bottle)
        if not path.exists():
            self.open("Library")
            return
        bottle = self.bottle = core.read_json(path / "bottle.json")
        self.intro(body, bottle["name"], f'{bottle["runner"]}  ·  {core.PROFILES[bottle["profile"]]}')
        body.append(actions(button("Run .exe or .msi", lambda: self.pick_program(bottle), "suggested-action"),
                            button("Add to library", lambda: self.pick_program(bottle, save=True)),
                            button("Stop session", lambda: self.confirm(
                                "Stop all Windows processes in this bottle?",
                                "Save your work in the running programs first.",
                                lambda: self.work("stop", "Stopping Wine…", lambda: core.stop_session(bottle)))),
                            button("Settings", lambda: self.bottle_form(bottle=bottle))))
        library = panel("Programs")
        if not bottle["programs"]:
            library.append(label("Add an executable to launch it again from here.", "muted"))
        for program in bottle["programs"]:
            library.append(label(Path(program).name))
            library.append(actions(button("Launch", lambda program=program: self.run_program(bottle, program)),
                                   button("Remove shortcut", lambda program=program: self.work(
                                       bottle["id"], "Updating library…",
                                       lambda: core.change_program(bottle, program, remove=True)))))
        body.append(library)

        tools = panel("Bottle tools")
        tools.append(actions(button("Wine configuration", lambda: self.bottle_action(bottle, "configure")),
                             button("Uninstall programs", lambda: self.bottle_action(bottle, "uninstall")),
                             button("Open files", lambda: self.open_file(path / "prefix" / "drive_c")),
                             button("View launch log", lambda: self.show_log(path / "launch.log"))))
        dependency = Gtk.DropDown.new_from_strings(list(core.DEPENDENCIES.values()))
        tools.append(dependency)
        tools.append(actions(button("Install dependency", lambda: self.confirm(
            "Install this dependency?", "This updates the selected bottle. Close its Windows programs first.",
            lambda: self.bottle_action(bottle, "dependency", list(core.DEPENDENCIES)[dependency.get_selected()])))))
        body.append(tools)

        snapshots = panel("Snapshots", "Restore a snapshot as a new bottle.")
        snapshots.append(actions(button("Take snapshot", lambda: self.work(
            bottle["id"], "Copying bottle…", lambda: core.snapshot_create(bottle)))))
        for snapshot, created in core.snapshots(bottle):
            snapshots.append(label(created.replace("T", " "), "muted"))
            snapshots.append(actions(button("Restore copy", lambda snapshot=snapshot: self.work(
                "restore", "Restoring snapshot…", lambda: core.snapshot_restore(bottle, snapshot.name)))))
        body.append(snapshots)
        body.append(actions(button("Archive bottle", lambda: self.confirm(
            "Move this bottle to the archive?", "The bottle files will be kept in Winux’s data directory.",
            lambda: self.work(bottle["id"], "Archiving bottle…", lambda: core.archive_bottle(bottle))))))

    def runners(self, body):
        self.intro(body, "Compatibility runners", "Choose the Wine build each bottle uses.")
        runner_status = core.runner_status()
        soda = panel("Soda", runner_status["soda"])
        soda.append(actions(button("Install latest stable", lambda: self.install_checked_runner(
            "soda", core.install_soda), "suggested-action")))
        versions = core.soda_installed()
        if versions:
            soda.append(label("Installed  •  " + ", ".join(versions), "muted"))
        body.append(soda)
        custom = panel("Nutty Redux Pro 1.0", f'{runner_status["nuttyredux"]}  ·  Pinned Soda base')
        custom.append(actions(button("Install runner", lambda: self.install_checked_runner(
            "nuttyredux", core.install_nuttyredux, core.REDUX), "suggested-action")))
        body.append(custom)
        body.append(panel("System Wine", runner_status["system"]))
        local = panel("Imported Wine build", runner_status["local"])
        local.append(actions(button("Import runner folder", lambda: self.choose(
            "Import a compatible runner", True, lambda path: self.work(
                "local-runner", "Importing runner…", lambda: core.import_runner(path))))))
        body.append(local)

    def install_checked_runner(self, key, install, version=None):
        def task():
            installed = install()
            return (installed if version else f"{installed} installed",
                    core.runner_launch_issue(version or installed))

        def done(result, error):
            if error is None and result[1]:
                self.message("Runner files installed", result[1])

        self.work(key, "Downloading, verifying, and preparing the runner…", task, complete=done)

    def optimize(self, body):
        self.intro(body, "Optimize", "Apply the Performance profile to reduce Wine logging and use GameMode when available.")
        tools = {"GameMode": "gamemoderun", "Vulkan tools": "vulkaninfo", "Winetricks": "winetricks"}
        statuses = [f"{name}  ·  {'Detected' if which(command) else 'Unavailable'}"
                    for name, command in tools.items()]
        body.append(panel("Host tools", "\n".join(statuses)))
        bottles = core.list_bottles()
        if not bottles:
            body.append(panel("No bottles yet", "Create a bottle to tune its launch profile."))
        for bottle in bottles:
            row = panel(bottle["name"], core.PROFILES[bottle["profile"]])
            row.append(actions(button("Enable Performance", lambda bottle=bottle: self.work(
                bottle["id"], "Applying profile…", lambda: core.optimize_bottle(bottle)))))
            body.append(row)

    def recharge(self, body):
        self.intro(body, "Recharge", "Check the upstream catalog for a newer stable runner.")
        state = core.STATE / "recharge.json"
        info = core.read_json(state) if state.exists() else {}
        current = panel("Soda releases", info.get("latest", "No release check yet"))
        if "checked" in info:
            current.append(label("Last checked  •  " + info["checked"], "muted"))
        if "error" in info:
            current.append(label(info["error"], "muted"))
        current.append(actions(button("Check now", lambda: self.work("recharge", "Checking Soda…", core.recharge),
                                      "suggested-action"),
                               button("Enable daily checks", lambda: self.set_timer(True)),
                               button("Disable daily checks", lambda: self.set_timer(False))))
        current.append(label("Daily checks require a systemd user session.", "muted"))
        body.append(current)

    def set_timer(self, enable):
        def update():
            args = ["systemctl", "--user", "enable" if enable else "disable", "--now", "winux-pro-recharge.timer"]
            result = subprocess.run(args, capture_output=True, text=True)
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or "The systemd user session is unavailable.")
            return "Daily checks enabled" if enable else "Daily checks disabled"
        self.work("timer", "Updating Recharge timer…", update)

    def bottle_form(self, source=None, bottle=None):
        dialog = Gtk.Dialog(title="Bottle settings" if bottle else ("Import prefix" if source else "New bottle"),
                            transient_for=self.window, modal=True)
        dialog.set_default_size(420, -1)
        content = dialog.get_content_area()
        content.set_spacing(10)
        for edge in ("top", "bottom", "start", "end"):
            getattr(content, "set_margin_" + edge)(18)
        name = Gtk.Entry(placeholder_text="Bottle name", max_length=80)
        if source:
            name.set_text(Path(source).name)
        if not bottle:
            content.append(label("Name"))
            content.append(name)
        family = core.runner_family(bottle["runner"]) if bottle else (
            "nuttyredux" if core.valid_runner(core.MANAGED / core.REDUX) else
            "soda" if core.soda_installed() else "system")
        runner = dropdown(core.RUNNERS, family)
        profile = dropdown(core.PROFILES, bottle["profile"] if bottle else "balanced")
        content.append(label("Runner"))
        content.append(runner)
        content.append(label("Launch profile"))
        content.append(profile)
        upgrade = Gtk.CheckButton(label="Switch to the newest installed Soda version")
        if bottle:
            content.append(upgrade)
            upgrade.set_sensitive(family == "soda")
            runner.connect("notify::selected", lambda widget, _: upgrade.set_sensitive(
                list(core.RUNNERS)[widget.get_selected()] == "soda"))
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        submit = dialog.add_button("Save" if bottle else "Import" if source else "Create", Gtk.ResponseType.ACCEPT)
        submit.add_css_class("suggested-action")
        submit.set_sensitive(bool(bottle or name.get_text().strip()))
        name.connect("changed", lambda widget: submit.set_sensitive(bool(widget.get_text().strip())))
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        name.set_activates_default(True)

        def respond(widget, response):
            selected_runner = list(core.RUNNERS)[runner.get_selected()]
            selected_profile = list(core.PROFILES)[profile.get_selected()]
            update_runner = upgrade.get_active() and selected_runner == "soda"
            bottle_name = name.get_text()
            widget.close()
            if response == Gtk.ResponseType.ACCEPT:
                if bottle:
                    self.work(bottle["id"], "Saving settings…", lambda: core.save_settings(
                        bottle, selected_runner, selected_profile, update_runner))
                else:
                    self.work("create", "Preparing bottle…", lambda: core.new_bottle(
                        bottle_name, selected_runner, selected_profile, source))

        dialog.connect("response", respond)
        dialog.present()

    def import_prefix(self):
        self.choose("Select a Wine or Bottles prefix", True, lambda path: self.bottle_form(source=path))

    def choose(self, title, folders, callback):
        action = Gtk.FileChooserAction.SELECT_FOLDER if folders else Gtk.FileChooserAction.OPEN
        dialog = Gtk.FileChooserNative(title=title, transient_for=self.window, modal=True, action=action,
                                       accept_label="Select", cancel_label="Cancel")
        if not folders:
            windows = Gtk.FileFilter(name="Windows programs")
            windows.add_suffix("exe")
            windows.add_suffix("msi")
            dialog.add_filter(windows)
        def picked(widget, response):
            chosen = widget.get_file()
            if response == Gtk.ResponseType.ACCEPT and chosen and chosen.get_path():
                callback(chosen.get_path())
            widget.destroy()
        dialog.connect("response", picked)
        dialog.show()

    def pick_program(self, bottle, save=False):
        def selected(path):
            if save:
                self.work(bottle["id"], "Adding program…", lambda: core.change_program(bottle, path))
            else:
                self.run_program(bottle, path)
        self.choose("Select a Windows program", False, selected)

    def run_program(self, bottle, path):
        self.bottle_action(bottle, "program", path)

    def bottle_action(self, bottle, kind, value=None):
        messages = {"program": "Windows program running…", "configure": "Wine configuration is open…",
                    "uninstall": "Windows uninstaller is open…", "dependency": "Installing dependency…"}
        self.work(bottle["id"], messages[kind], lambda: core.run_bottle(bottle, kind, value))

    def open_file(self, path):
        self.open_uri(path.as_uri())

    def open_uri(self, uri):
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except GLib.Error as error:
            self.message("Couldn’t open location", str(error))

    def show_log(self, log):
        try:
            with log.open("rb") as stream:
                stream.seek(max(0, log.stat().st_size - 96_000))
                text = stream.read().decode(errors="replace")
        except OSError as error:
            self.message("Launch log unavailable", str(error))
            return
        self.text_report("Launch log", text)

    def text_report(self, title, text):
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.set_default_size(740, 470)
        scrolled = Gtk.ScrolledWindow(vexpand=True)
        view = Gtk.TextView(editable=False, monospace=True)
        view.get_buffer().set_text(text)
        scrolled.set_child(view)
        dialog.get_content_area().append(scrolled)
        dialog.add_button("Close", Gtk.ResponseType.CLOSE)
        dialog.connect("response", lambda widget, _: widget.close())
        dialog.present()

    def prompt(self, title, description, fields, callback):
        dialog = Gtk.Dialog(title=title, transient_for=self.window, modal=True)
        dialog.set_default_size(440, -1)
        form = dialog.get_content_area()
        form.set_spacing(8)
        for edge in ("top", "bottom", "start", "end"):
            getattr(form, "set_margin_" + edge)(16)
        form.append(label(description, "muted"))
        entries = []
        for caption, initial in fields:
            caption_label = label(caption)
            entry = Gtk.Entry(text=initial, activates_default=True)
            caption_label.set_mnemonic_widget(entry)
            entry.update_property([Gtk.AccessibleProperty.LABEL], [caption])
            form.append(caption_label)
            form.append(entry)
            entries.append(entry)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        submit = dialog.add_button("Continue", Gtk.ResponseType.ACCEPT)
        submit.add_css_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        submit.set_sensitive(bool(entries[0].get_text().strip()))
        entries[0].connect("changed", lambda widget: submit.set_sensitive(bool(widget.get_text().strip())))

        def respond(widget, response):
            values = [entry.get_text() for entry in entries]
            widget.close()
            if response == Gtk.ResponseType.ACCEPT:
                callback(*values)

        dialog.connect("response", respond)
        dialog.present()

    def confirm(self, title, detail, callback):
        self.message(title, detail, callback)

    def message(self, title, detail, callback=None):
        dialog = Gtk.MessageDialog(transient_for=self.window, modal=True, text=title, secondary_text=detail)
        dialog.add_button("Cancel" if callback else "Close", Gtk.ResponseType.CLOSE)
        if callback:
            dialog.add_button("Continue", Gtk.ResponseType.ACCEPT)
        def respond(widget, response):
            widget.close()
            if response == Gtk.ResponseType.ACCEPT and callback:
                callback()
        dialog.connect("response", respond)
        dialog.present()

    def work(self, key, message, operation, complete=None):
        if key in self.jobs:
            self.message("Work in progress", "Wait for the current operation to finish.")
            return
        self.jobs.add(key)
        self.status.set_text(message)
        self.spinner.start()
        if key == "next" and self.page in {"Workspace", "Next bottle"}:
            self.new_button.set_sensitive(False)
        self.hold()

        def finish(result, error):
            self.jobs.discard(key)
            if not self.jobs:
                self.spinner.stop()
            try:
                if complete and self.window.get_visible():
                    complete(result, error)
            except Exception as callback_error:
                error = callback_error
            if self.window.get_visible():
                summary = result[0] if isinstance(result, tuple) else result
                self.status.set_text("Action failed" if error else summary if isinstance(summary, str) and
                                     len(summary) < 140 else "Ready")
                if error:
                    self.message("Couldn’t complete the action", str(error))
                    self.render()
                elif isinstance(result, dict):
                    self.open("Bottle", result)
                else:
                    self.render()
            self.release()
            return GLib.SOURCE_REMOVE

        def worker():
            try:
                result = operation()
            except Exception as error:
                GLib.idle_add(finish, None, error)
            else:
                GLib.idle_add(finish, result, None)

        Thread(target=worker, daemon=True).start()
