using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    internal sealed class KeyIndicatorSettings
    {
        public bool enabled { get; set; }
        public string style { get; set; }
        public string position { get; set; }
        public string size { get; set; }
    }

    internal sealed class KeyIndicator : IDisposable
    {
        private static readonly int[] Keys = { 0x14, 0x90, 0x91 };
        private static readonly string[] Names = { "Caps Lock", "Num Lock", "Scroll Lock" };
        private readonly Timer timer = new Timer { Interval = 65 };
        private readonly bool[] states = new bool[Keys.Length];
        private readonly Func<bool> captureActive;
        private KeyIndicatorSettings settings;
        private KeyIndicatorPopup popup;

        public KeyIndicator(Func<bool> captureActive)
        {
            this.captureActive = captureActive;
            timer.Tick += (sender, args) => Sample();
        }

        public void Configure(KeyIndicatorSettings next)
        {
            Dismiss();
            settings = next;
            timer.Stop();
            if (settings.enabled)
            {
                for (int i = 0; i < Keys.Length; i++)
                    states[i] = IsOn(Keys[i]);
                timer.Start();
            }
        }

        private void Sample()
        {
            for (int i = 0; i < Keys.Length; i++)
            {
                bool state = IsOn(Keys[i]);
                if (states[i] == state)
                    continue;
                states[i] = state;
                if (!captureActive())
                    Show(Names[i], state);
            }
        }

        public void Preview()
        {
            if (captureActive())
                throw new InvalidOperationException("请先完成当前截图");
            Show(Names[0], IsOn(Keys[0]));
        }

        private void Show(string name, bool state)
        {
            Dismiss();
            IntPtr foreground = GetForegroundWindow();
            Screen screen = foreground == IntPtr.Zero ? Screen.FromPoint(Cursor.Position) : Screen.FromHandle(foreground);
            popup = new KeyIndicatorPopup(name, state, settings, screen);
            popup.FormClosed += (sender, args) => popup = null;
            popup.Show();
        }

        public void Dismiss()
        {
            if (popup != null)
                popup.Close();
        }

        public void Dispose()
        {
            timer.Dispose();
            Dismiss();
        }

        private static bool IsOn(int key)
        {
            return (GetKeyState(key) & 1) != 0;
        }

        [DllImport("user32.dll")]
        private static extern short GetKeyState(int key);
        [DllImport("user32.dll")]
        private static extern IntPtr GetForegroundWindow();
    }

    internal sealed class KeyIndicatorPopup : Form
    {
        private readonly Timer dismiss = new Timer { Interval = 1250 };
        private readonly string keyName;
        private readonly string state;
        private readonly Font keyFont;
        private readonly Font stateFont;
        private readonly Color stateColor;
        private readonly int pad;
        private readonly int stateHeight;

        public KeyIndicatorPopup(string keyName, bool enabled, KeyIndicatorSettings settings, Screen screen)
        {
            this.keyName = keyName;
            state = enabled ? "已开启" : "已关闭";
            Text = "Focus Time · " + keyName + " " + state;
            AccessibleName = Text;
            AccessibleRole = AccessibleRole.Alert;
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            TopMost = true;
            Opacity = 0.96;
            DoubleBuffered = true;

            bool light = settings.style == "light";
            bool green = settings.style == "green";
            BackColor = light ? Color.FromArgb(248, 251, 248) :
                green ? Color.FromArgb(36, 62, 49) : Color.FromArgb(33, 36, 35);
            ForeColor = light ? Color.FromArgb(30, 48, 39) : Color.White;
            stateColor = enabled
                ? (light ? Color.FromArgb(31, 104, 72) : Color.FromArgb(174, 230, 194))
                : (light ? Color.FromArgb(74, 86, 80) : Color.FromArgb(214, 220, 217));
            if (SystemInformation.HighContrast)
            {
                BackColor = SystemColors.Window;
                ForeColor = stateColor = SystemColors.WindowText;
                Opacity = 0.99;
            }

            IntPtr monitor = MonitorFromPoint(new Point(screen.Bounds.Left, screen.Bounds.Top), 2);
            uint dpiX, dpiY;
            double factor = GetDpiForMonitor(monitor, 0, out dpiX, out dpiY) == 0 ? dpiX / 96.0 : 1;
            factor *= settings.size == "small" ? 0.84 : settings.size == "large" ? 1.25 : 1;
            pad = (int)Math.Round(14 * factor);
            stateHeight = (int)Math.Round(23 * factor);
            keyFont = new Font("Segoe UI", (float)(16 * factor), FontStyle.Bold, GraphicsUnit.Pixel);
            stateFont = new Font("Microsoft YaHei UI", (float)(14 * factor), GraphicsUnit.Pixel);
            ClientSize = new Size(Math.Max((int)Math.Round(146 * factor),
                TextRenderer.MeasureText(keyName, keyFont).Width + pad * 2),
                (int)Math.Round(67 * factor));
            Rectangle area = screen.WorkingArea;
            int x = settings.position.EndsWith("left") ? area.Left + pad :
                settings.position.EndsWith("right") ? area.Right - Width - pad : area.Left + (area.Width - Width) / 2;
            int y = settings.position.StartsWith("top") ? area.Top + pad : area.Bottom - Height - pad;
            Location = new Point(x, y);
            using (GraphicsPath shape = CapturePanel.RoundedRectangle(ClientRectangle, Math.Max(6, pad - 3)))
                Region = new Region(shape);
            dismiss.Tick += (sender, args) => Close();
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams parameters = base.CreateParams;
                const int Transparent = 0x20, ToolWindow = 0x80, NoActivate = 0x08000000;
                parameters.ExStyle |= Transparent | ToolWindow | NoActivate;
                return parameters;
            }
        }

        protected override void OnShown(EventArgs args)
        {
            base.OnShown(args);
            AccessibilityNotifyClients(AccessibleEvents.SystemAlert, -1);
            dismiss.Start();
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            const TextFormatFlags centered = TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter;
            int nameHeight = Height - stateHeight - pad;
            TextRenderer.DrawText(args.Graphics, keyName, keyFont, new Rectangle(0, 3, Width, nameHeight), ForeColor, centered);
            TextRenderer.DrawText(args.Graphics, state, stateFont, new Rectangle(0, nameHeight, Width, stateHeight), stateColor, centered);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                dismiss.Dispose();
                keyFont.Dispose();
                stateFont.Dispose();
            }
            base.Dispose(disposing);
        }

        [DllImport("user32.dll")]
        private static extern IntPtr MonitorFromPoint(Point point, uint flags);
        [DllImport("shcore.dll")]
        private static extern int GetDpiForMonitor(IntPtr monitor, int type, out uint x, out uint y);
    }
}
