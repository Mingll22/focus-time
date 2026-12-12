using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    internal sealed class ClipboardConfirmation : Form
    {
        private readonly string message = CaptureLanguage.Text("已添加到剪贴板", "Copied to clipboard");
        private const int WsExTransparent = 0x20;
        private const int WsExToolWindow = 0x80;
        private const int WsExNoActivate = 0x08000000;
        private readonly Timer dismiss = new Timer { Interval = 1400 };
        private readonly Font messageFont = new Font("Microsoft YaHei UI", 16, GraphicsUnit.Pixel);

        public ClipboardConfirmation(Rectangle area)
        {
            Text = message;
            AccessibleName = message;
            AccessibleRole = AccessibleRole.Alert;
            FormBorderStyle = FormBorderStyle.None;
            ShowInTaskbar = false;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            TopMost = true;
            // A layered, transparent window lets clicks reach the underlying application.
            Opacity = 0.98;
            BackColor = SystemInformation.HighContrast ? SystemColors.Window : Color.FromArgb(62, 62, 62);
            ForeColor = SystemInformation.HighContrast ? SystemColors.WindowText : Color.White;
            ClientSize = new Size(CaptureLanguage.English ? 210 : 160, 150);
            Location = new Point(area.Left + (area.Width - Width) / 2, area.Top + (area.Height - Height) / 2);
            DoubleBuffered = true;
            using (GraphicsPath shape = CapturePanel.RoundedRectangle(ClientRectangle, 12))
                Region = new Region(shape);
            dismiss.Tick += (sender, args) => Close();
        }

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams parameters = base.CreateParams;
                parameters.ExStyle |= WsExTransparent | WsExToolWindow | WsExNoActivate;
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
            base.OnPaint(args);
            Graphics graphics = args.Graphics;
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            GraphicsState state = graphics.Save();
            graphics.TranslateTransform((Width - 56) / 2, 20);
            graphics.ScaleTransform(3.5f, 3.5f);
            using (var pen = new Pen(ForeColor, 0.9f) { LineJoin = LineJoin.Round })
                CaptureToolbar.DrawCheck(graphics, pen);
            graphics.Restore(state);
            TextRenderer.DrawText(graphics, message, messageFont, new Rectangle(0, 96, Width, 32), ForeColor,
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine);
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                dismiss.Dispose();
                messageFont.Dispose();
            }
            base.Dispose(disposing);
        }
    }
}
