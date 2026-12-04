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
        private static readonly string[] Keycaps = { "A", "1", "↓" };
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
                    Show(i, state);
            }
        }

        public void Preview()
        {
            if (captureActive())
                throw new InvalidOperationException("请先完成当前截图");
            Show(0, IsOn(Keys[0]));
        }

        private void Show(int key, bool state)
        {
            Dismiss();
            IntPtr foreground = GetForegroundWindow();
            Screen screen = foreground == IntPtr.Zero ? Screen.FromPoint(Cursor.Position) : Screen.FromHandle(foreground);
            popup = new KeyIndicatorPopup(Names[key], Keycaps[key], state, settings, screen);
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
        private readonly string keycap;
        private readonly bool locked;
        private readonly Font keyFont;
        private readonly Font stateFont;
        private readonly Color inactive;
        private readonly int pad;
        private readonly int keySize;
        private readonly int lockWidth;
        private readonly int unlockWidth;

        public KeyIndicatorPopup(string keyName, string keycap, bool enabled, KeyIndicatorSettings settings, Screen screen)
        {
            this.keycap = keycap;
            locked = enabled;
            Text = "Focus Time · " + keyName + (enabled ? " 已开启" : " 已关闭");
            AccessibleName = Text;
            AccessibleRole = AccessibleRole.Alert;
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            TopMost = true;
            DoubleBuffered = true;

            bool light = settings.style == "light";
            bool green = settings.style == "green";
            Opacity = light ? 0.96 : 0.89;
            BackColor = light ? Color.FromArgb(246, 250, 247) :
                green ? Color.FromArgb(25, 49, 37) : Color.FromArgb(13, 15, 14);
            ForeColor = light ? Color.FromArgb(24, 44, 33) : Color.White;
            inactive = light ? Color.FromArgb(99, 119, 106) : Color.FromArgb(148, 155, 150);
            if (SystemInformation.HighContrast)
            {
                BackColor = SystemColors.Window;
                ForeColor = SystemColors.WindowText;
                inactive = SystemColors.GrayText;
                Opacity = 0.99;
            }

            IntPtr monitor = MonitorFromPoint(new Point(screen.Bounds.Left, screen.Bounds.Top), 2);
            uint dpiX, dpiY;
            double factor = GetDpiForMonitor(monitor, 0, out dpiX, out dpiY) == 0 ? dpiX / 96.0 : 1;
            factor *= settings.size == "small" ? 0.84 : settings.size == "large" ? 1.25 : 1;
            pad = (int)Math.Round(13 * factor);
            keySize = (int)Math.Round(27 * factor);
            keyFont = new Font("Segoe UI Semibold", (float)(18 * factor), GraphicsUnit.Pixel);
            stateFont = new Font("Segoe UI", (float)(24 * factor), GraphicsUnit.Pixel);
            lockWidth = TextRenderer.MeasureText("Lock", stateFont).Width;
            unlockWidth = TextRenderer.MeasureText("UnLock", stateFont).Width;
            ClientSize = new Size(pad * 4 + keySize + lockWidth + unlockWidth, keySize + pad * 2);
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
            var key = new Rectangle(pad, pad, keySize, keySize);
            args.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (GraphicsPath frame = CapturePanel.RoundedRectangle(key, 4))
            using (var pen = new Pen(locked ? ForeColor : inactive))
                args.Graphics.DrawPath(pen, frame);
            using (var glyph = new GraphicsPath())
            using (StringFormat format = StringFormat.GenericTypographic)
            using (var transform = new Matrix())
            using (var ink = new SolidBrush(locked ? ForeColor : inactive))
            {
                // The font's line box differs from the visible shape, particularly for digits and arrows.
                glyph.AddString(keycap, keyFont.FontFamily, (int)keyFont.Style, keyFont.Size,
                    PointF.Empty, format);
                RectangleF bounds = glyph.GetBounds();
                transform.Translate(key.X + (key.Width - bounds.Width) / 2 - bounds.X,
                    key.Y + (key.Height - bounds.Height) / 2 - bounds.Y);
                glyph.Transform(transform);
                args.Graphics.FillPath(ink, glyph);
            }
            int stateX = key.Right + pad * 2;
            TextRenderer.DrawText(args.Graphics, "Lock", stateFont,
                new Rectangle(stateX, 0, lockWidth, Height), locked ? ForeColor : inactive, centered);
            TextRenderer.DrawText(args.Graphics, "UnLock", stateFont,
                new Rectangle(stateX + lockWidth, 0, unlockWidth, Height), locked ? inactive : ForeColor, centered);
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
