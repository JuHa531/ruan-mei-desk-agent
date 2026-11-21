"""Close choices for the Windows desktop host, on its WinForms UI thread."""


from pathlib import Path


PREFERENCE_FILE = Path(__file__).with_name("desktop-profile") / "close-action.txt"


def attach_close_menu(window, pet):
    from System import Action
    from System.Drawing import SystemIcons
    from System.Windows.Forms import (
        CloseReason, ContextMenuStrip, MessageBox, NotifyIcon, ToolStripMenuItem,
    )

    owner = window.native
    tray = NotifyIcon()
    tray.Text = "梅梅"
    tray.Icon = owner.Icon or SystemIcons.Application
    menu = ContextMenuStrip()
    exiting = False

    def restore(*_):
        owner.Show()
        from window_focus import raise_native_window
        raise_native_window(owner.Handle.ToInt64())

    def quit_app(*_):
        nonlocal exiting
        exiting = True
        owner.Close()

    def add_action(caption, action):
        item = ToolStripMenuItem(caption)
        item.Click += action
        menu.Items.Add(item)
        return item

    add_action("打开梅梅", restore)
    toggle = add_action("启用桌宠", lambda *_: pet.toggle())
    settings = add_action("桌宠设置", lambda *_: pet.settings())

    def refresh_pet_items(*_):
        state = pet.status()
        toggle.Text = "收起桌宠" if state["enabled"] else "启用桌宠"
        toggle.Enabled = state["enabled"] or state["available"]
        settings.Enabled = state["available"]

    menu.Opening += refresh_pet_items
    behavior = ToolStripMenuItem("关闭主窗口时")
    menu.Items.Add(behavior)
    add_action("完全退出", quit_app)
    try:
        exit_on_close = PREFERENCE_FILE.read_text(encoding="utf-8").strip() == "exit"
    except (OSError, UnicodeError):
        exit_on_close = False

    def select_action(sender, _):
        nonlocal exit_on_close
        selected = sender == exit_item
        try:
            PREFERENCE_FILE.parent.mkdir(parents=True, exist_ok=True)
            temporary = PREFERENCE_FILE.with_suffix(".tmp")
            temporary.write_text("exit" if selected else "tray", encoding="utf-8")
            temporary.replace(PREFERENCE_FILE)
        except OSError:
            MessageBox.Show("关闭方式保存失败，请重试。", "梅梅")
            return
        exit_on_close = selected
        exit_item.Checked = selected
        tray_item.Checked = not selected

    tray_item = ToolStripMenuItem("收起到托盘")
    exit_item = ToolStripMenuItem("完全退出")
    for item in (tray_item, exit_item):
        item.Click += select_action
        behavior.DropDownItems.Add(item)
    exit_item.Checked = exit_on_close
    tray_item.Checked = not exit_on_close
    tray.ContextMenuStrip = menu
    tray.DoubleClick += restore
    tray.Visible = True

    def closing(_, event):
        if exiting or exit_on_close or event.Cancel or event.CloseReason != CloseReason.UserClosing:
            return
        event.Cancel = True
        owner.Hide()

    def closed(*_):
        tray.Dispose()
        menu.Dispose()

    owner.FormClosing += closing
    owner.FormClosed += closed


    # The page bridge runs on a worker thread. Handle its title-bar button on
    # the owning UI thread without initiating Windows shutdown for a tray hide.
    def titlebar_close():
        if exit_on_close:
            quit_app()
        else:
            owner.Hide()

    def request_close():
        owner.BeginInvoke(Action(titlebar_close))

    return request_close
