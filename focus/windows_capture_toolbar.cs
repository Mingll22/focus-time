using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    internal enum CaptureIcon { Select, Brush, Rectangle, Ellipse, Line, Arrow, Text, Swatch, StrokeWidth, Undo, Remove, Note, Pin, Cancel, Confirm }

    internal class CapturePanel : Panel
    {
        public static readonly Color Ink = Color.FromArgb(32, 41, 36);
        public static readonly Color Accent = Color.FromArgb(38, 113, 87);
        private static readonly Color Outline = Color.FromArgb(204, 218, 209);
        private const int Radius = 12;

        public CapturePanel()
        {
            BackColor = Color.FromArgb(250, 252, 250);
            ForeColor = Ink;
            Cursor = Cursors.Default;
            TabStop = false;
            DoubleBuffered = true;
            ResizeRedraw = true;
            UpdateRegion();
        }

        protected override void OnSizeChanged(EventArgs args)
        {
            base.OnSizeChanged(args);
            UpdateRegion();
        }

        private void UpdateRegion()
        {
            // Let Windows expose the live preview at the corners when the panel moves.
            int radius = Math.Min(Radius, Math.Min(ClientSize.Width, ClientSize.Height) / 2);
            if (radius == 0)
                Region = null;
            else
                using (GraphicsPath shape = RoundedRectangle(ClientRectangle, radius))
                    Region = new Region(shape);
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            base.OnPaint(args);
            int radius = Math.Min(Radius, (Math.Min(ClientSize.Width, ClientSize.Height) - 1) / 2);
            if (radius <= 0)
                return;
            Graphics graphics = args.Graphics;
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            var bounds = new RectangleF(0.5f, 0.5f, ClientSize.Width - 1, ClientSize.Height - 1);
            using (GraphicsPath path = RoundedRectangle(bounds, radius))
            using (var border = new Pen(Outline))
                graphics.DrawPath(border, path);
        }

        internal static GraphicsPath RoundedRectangle(RectangleF rect, int radius)
        {
            var path = new GraphicsPath();
            int diameter = radius * 2;
            path.AddArc(rect.Left, rect.Top, diameter, diameter, 180, 90);
            path.AddArc(rect.Right - diameter, rect.Top, diameter, diameter, 270, 90);
            path.AddArc(rect.Right - diameter, rect.Bottom - diameter, diameter, diameter, 0, 90);
            path.AddArc(rect.Left, rect.Bottom - diameter, diameter, diameter, 90, 90);
            path.CloseFigure();
            return path;
        }
    }

    internal sealed class CaptureToolbar : CapturePanel
    {
        private const int PaddingX = 6;
        private const int PaddingY = 5;
        private const int SeparatorWidth = 13;
        private readonly int buttonHeight;
        private readonly List<int> separators = new List<int>();
        private readonly ToolTip help = new ToolTip
        {
            InitialDelay = 550, ReshowDelay = 550, AutoPopDelay = 2400, ShowAlways = true,
        };
        private readonly Timer focusDelay = new Timer { Interval = 550 };
        private IconButton helpTarget;
        private int nextX = PaddingX;

        internal static void DrawCheck(Graphics graphics, Pen pen)
        {
            graphics.DrawLines(pen, new[] { new Point(2, 8), new Point(6, 12), new Point(14, 4) });
        }

        internal static void DrawPin(Graphics graphics, Pen pen)
        {
            GraphicsState state = graphics.Save();
            graphics.TranslateTransform(8, 8);
            graphics.RotateTransform(38f);
            graphics.TranslateTransform(-8, -8);
            graphics.DrawLines(pen, new[] { new Point(4, 2), new Point(12, 2), new Point(10, 4),
                new Point(10, 7), new Point(12, 9), new Point(12, 10), new Point(4, 10),
                new Point(4, 9), new Point(6, 7), new Point(6, 4), new Point(4, 2) });
            graphics.DrawLine(pen, 8, 10, 8, 15);
            graphics.Restore(state);
        }

        public CaptureToolbar(string name, int buttonHeight)
        {
            this.buttonHeight = buttonHeight;
            AccessibleName = name;
            Height = buttonHeight + 2 * PaddingY;
            Visible = false;
            focusDelay.Tick += (sender, args) =>
            {
                focusDelay.Stop();
                if (helpTarget != null && helpTarget.Focused && helpTarget.Visible)
                    help.Show(helpTarget.AccessibleName, helpTarget, 0, helpTarget.Height + 3, 2400);
            };
        }

        public IconButton AddButton(CaptureIcon icon, string label, Action action,
            int width = 42, Color swatch = default(Color), float strokeWidth = 0)
        {
            var button = new IconButton(icon, label, swatch, strokeWidth)
            {
                Size = new Size(width, buttonHeight),
                Location = new Point(nextX, PaddingY),
                TabIndex = Controls.Count,
                BackColor = BackColor,
            };
            button.Click += (sender, args) => action();
            button.GotFocus += (sender, args) =>
            {
                if (button.ClientRectangle.Contains(button.PointToClient(Cursor.Position)))
                    return;
                helpTarget = button;
                focusDelay.Start();
            };
            button.LostFocus += (sender, args) =>
            {
                if (helpTarget == button)
                {
                    focusDelay.Stop();
                    help.Hide(button);
                    helpTarget = null;
                }
            };
            Controls.Add(button);
            help.SetToolTip(button, label);
            nextX += button.Width;
            Width = nextX + PaddingX;
            return button;
        }

        public void SetOption(IconButton button, string label, string glyph)
        {
            button.SetLabel(label, glyph);
            help.SetToolTip(button, label);
        }

        public void AddSeparator()
        {
            separators.Add(nextX + SeparatorWidth / 2);
            nextX += SeparatorWidth;
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            base.OnPaint(args);
            using (var divider = new Pen(Color.FromArgb(222, 231, 224)))
                foreach (int x in separators)
                    args.Graphics.DrawLine(divider, x, 12, x, Height - 12);
        }

        protected override void Dispose(bool disposing)
        {
            base.Dispose(disposing);
            if (disposing)
            {
                focusDelay.Dispose();
                help.Dispose();
            }
        }

        internal sealed class IconButton : Button
        {
            private const int IconGridSize = 16;
            private const int IconSize = 24;
            private const float GlyphStrokeScale = 0.8f;
            private static readonly Color SelectedColor = Color.FromArgb(228, 242, 233);
            private static readonly Color HoverColor = Color.FromArgb(236, 243, 238);
            private static readonly Color PressedColor = Color.FromArgb(218, 234, 224);
            private static readonly Color CancelColor = Color.FromArgb(163, 59, 78);
            private readonly CaptureIcon icon;
            private readonly Color swatch;
            private readonly float strokeWidth;
            private string labelGlyph;
            private bool hovered;
            private bool pressed;
            private bool active;

            public IconButton(CaptureIcon icon, string label, Color swatch, float strokeWidth)
            {
                this.icon = icon;
                this.swatch = swatch;
                this.strokeWidth = strokeWidth;
                AccessibleName = label;
                FlatStyle = FlatStyle.Flat;
                TabStop = true;
                UseVisualStyleBackColor = false;
                Cursor = Cursors.Hand;
            }

            internal void SetLabel(string label, string glyph)
            {
                AccessibleName = label;
                labelGlyph = glyph;
                Invalidate();
            }

            public void SetActive(bool value)
            {
                if (value == active)
                    return;
                active = value;
                AccessibleDescription = value ? "已选中" : null;
                Invalidate();
            }

            protected override void OnMouseEnter(EventArgs args)
            {
                base.OnMouseEnter(args);
                hovered = true;
                Invalidate();
            }

            protected override void OnMouseLeave(EventArgs args)
            {
                base.OnMouseLeave(args);
                hovered = false;
                Invalidate();
            }

            protected override void OnMouseDown(MouseEventArgs args)
            {
                base.OnMouseDown(args);
                if (args.Button == MouseButtons.Left)
                {
                    pressed = true;
                    Invalidate();
                }
            }

            protected override void OnMouseCaptureChanged(EventArgs args)
            {
                base.OnMouseCaptureChanged(args);
                if (!Capture)
                {
                    pressed = false;
                    Invalidate();
                }
            }

            protected override void OnPaint(PaintEventArgs args)
            {
                Graphics graphics = args.Graphics;
                graphics.Clear(BackColor);
                graphics.SmoothingMode = SmoothingMode.AntiAlias;
                bool primary = icon == CaptureIcon.Confirm;
                Color foreground = primary ? Color.White : icon == CaptureIcon.Cancel ? CancelColor : active ? Accent : Ink;
                if (!Enabled)
                    foreground = Color.FromArgb(169, 180, 173);

                Color fill = BackColor;
                if (primary)
                    fill = hovered || pressed ? Color.FromArgb(28, 91, 68) : Accent;
                else if (pressed && hovered)
                    fill = PressedColor;
                else if (active)
                    fill = SelectedColor;
                else if (hovered)
                    fill = HoverColor;

                using (GraphicsPath body = RoundedRectangle(new RectangleF(1.5f, 1.5f, Width - 3, Height - 3), 8))
                {
                    if (fill != BackColor)
                    {
                        using (var background = new SolidBrush(fill))
                            graphics.FillPath(background, body);
                    }
                    if (Focused && ShowFocusCues)
                    {
                        using (var focus = new Pen(primary ? Color.White : Accent) { DashStyle = DashStyle.Dot })
                            graphics.DrawPath(focus, body);
                    }
                }

                if (labelGlyph != null)
                {
                    TextRenderer.DrawText(graphics, labelGlyph, Font, ClientRectangle, foreground,
                        TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
                    return;
                }

                graphics.PixelOffsetMode = PixelOffsetMode.Half;
                graphics.TranslateTransform((Width - IconSize) / 2f, (Height - IconSize) / 2f);
                float iconScale = (float)IconSize / IconGridSize;
                graphics.ScaleTransform(iconScale, iconScale);
                using (var pen = new Pen(foreground, (primary ? 2.2f : 1.85f) * GlyphStrokeScale)
                {
                    StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round,
                })
                    DrawIcon(graphics, pen);
            }

            private void DrawIcon(Graphics graphics, Pen pen)
            {
                switch (icon)
                {
                    case CaptureIcon.Select:
                        graphics.DrawLines(pen, new[] { new Point(3, 2), new Point(13, 9), new Point(8, 10),
                            new Point(5, 14), new Point(3, 2) });
                        break;
                    case CaptureIcon.Brush:
                        graphics.DrawLines(pen, new[] { new Point(2, 14), new Point(3, 10), new Point(11, 2),
                            new Point(14, 5), new Point(6, 13), new Point(2, 14) });
                        graphics.DrawLine(pen, 9, 4, 12, 7);
                        break;
                    case CaptureIcon.Rectangle:
                        graphics.DrawRectangle(pen, 1.5f, 3, 13, 10);
                        break;
                    case CaptureIcon.Ellipse:
                        graphics.DrawEllipse(pen, 1.5f, 3, 13, 10);
                        break;
                    case CaptureIcon.Line:
                        graphics.DrawLine(pen, 2, 8, 14, 8);
                        break;
                    case CaptureIcon.Arrow:
                        graphics.DrawLine(pen, 2, 14, 14, 2);
                        graphics.DrawLines(pen, new[] { new Point(8, 2), new Point(14, 2), new Point(14, 8) });
                        break;
                    case CaptureIcon.Text:
                        graphics.DrawLine(pen, 2, 3, 14, 3);
                        graphics.DrawLine(pen, 8, 3, 8, 14);
                        break;
                    case CaptureIcon.Swatch:
                        using (var brush = new SolidBrush(swatch))
                            graphics.FillEllipse(brush, 3, 3, 10, 10);
                        using (var rim = new Pen(Color.FromArgb(161, 174, 166)))
                            graphics.DrawEllipse(rim, 3, 3, 10, 10);
                        if (active)
                            graphics.DrawEllipse(pen, 1, 1, 14, 14);
                        break;
                    case CaptureIcon.StrokeWidth:
                        pen.Width = strokeWidth * IconGridSize / IconSize;
                        graphics.DrawLine(pen, 3, 8, 13, 8);
                        break;
                    case CaptureIcon.Undo:
                        graphics.DrawLines(pen, new[] { new Point(5, 3), new Point(1, 7), new Point(5, 11) });
                        graphics.DrawBezier(pen, 2, 7, 7, 7, 14, 5, 14, 12.5f);
                        break;
                    case CaptureIcon.Remove:
                        graphics.DrawLine(pen, 2.5f, 4, 13.5f, 4);
                        graphics.DrawLines(pen, new[] { new PointF(6, 4), new PointF(6, 2.5f),
                            new PointF(10, 2.5f), new PointF(10, 4) });
                        graphics.DrawLines(pen, new[] { new PointF(4, 4), new PointF(4.8f, 13),
                            new PointF(11.2f, 13), new PointF(12, 4) });
                        graphics.DrawLine(pen, 6.8f, 6.5f, 6.8f, 10.5f);
                        graphics.DrawLine(pen, 9.2f, 6.5f, 9.2f, 10.5f);
                        break;
                    case CaptureIcon.Note:
                        graphics.DrawLines(pen, new[] { new Point(4, 12), new Point(1, 12), new Point(1, 2),
                            new Point(15, 2), new Point(15, 12), new Point(8, 12), new Point(4, 15), new Point(4, 12) });
                        graphics.DrawLine(pen, 4, 6, 12, 6);
                        graphics.DrawLine(pen, 4, 9, 9, 9);
                        break;
                    case CaptureIcon.Pin:
                        DrawPin(graphics, pen);
                        break;
                    case CaptureIcon.Cancel:
                        graphics.DrawLine(pen, 2.5f, 2.5f, 13.5f, 13.5f);
                        graphics.DrawLine(pen, 13.5f, 2.5f, 2.5f, 13.5f);
                        break;
                    case CaptureIcon.Confirm:
                        DrawCheck(graphics, pen);
                        break;
                }
            }
        }
    }
}
