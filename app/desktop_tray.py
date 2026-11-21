"""Close choices for the Windows desktop host, on its WinForms UI thread."""


def attach_close_menu(window):
    from System.Drawing import SystemIcons
    from System.Windows.Forms import (
        Button, CloseReason, ContextMenuStrip, DialogResult, FlowDirection,
        FlowLayoutPanel, Form, FormBorderStyle, FormStartPosition, Label,
        NotifyIcon, Padding, ToolStripMenuItem,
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
        tray.Visible = False

    def quit_app(*_):
        nonlocal exiting
        exiting = True
        owner.Close()

    for caption, action in [("打开梅梅", restore), ("完全退出", quit_app)]:
        item = ToolStripMenuItem(caption)
        item.Click += action
        menu.Items.Add(item)
    tray.ContextMenuStrip = menu
    tray.DoubleClick += restore

    def closing(_, event):
        if exiting or event.Cancel or event.CloseReason != CloseReason.UserClosing:
            return
        dialog = Form()
        try:
            dialog.Text = "关闭梅梅"
            dialog.FormBorderStyle = FormBorderStyle.FixedDialog
            dialog.MaximizeBox = dialog.MinimizeBox = dialog.ShowInTaskbar = False
            dialog.StartPosition = FormStartPosition.CenterParent
            dialog.AutoSize = True
            layout = FlowLayoutPanel()
            layout.AutoSize = True
            layout.Padding = Padding(12)
            layout.FlowDirection = FlowDirection.TopDown
            label = Label()
            label.AutoSize = True
            label.Text = "收起后，可双击系统托盘里的梅梅图标返回对话。"
            layout.Controls.Add(label)
            buttons = FlowLayoutPanel()
            buttons.AutoSize = True
            for caption, result in [("收起到托盘", DialogResult.Yes),
                                    ("完全退出", DialogResult.No),
                                    ("取消", DialogResult.Cancel)]:
                button = Button()
                button.Text = caption
                button.AutoSize = True
                button.DialogResult = result
                buttons.Controls.Add(button)
                if result == DialogResult.Cancel:
                    dialog.CancelButton = button
            layout.Controls.Add(buttons)
            dialog.Controls.Add(layout)
            choice = dialog.ShowDialog(owner)
        finally:
            dialog.Dispose()
        event.Cancel = choice != DialogResult.No
        if choice == DialogResult.Yes:
            tray.Visible = True
            owner.Hide()

    def closed(*_):
        tray.Dispose()
        menu.Dispose()

    def visible_changed(*_):
        if owner.Visible:
            tray.Visible = False

    owner.VisibleChanged += visible_changed
    owner.FormClosing += closing
    owner.FormClosed += closed
