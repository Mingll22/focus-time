using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Text;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    internal static class CaptureLanguage
    {
        // Each capture command sets the language on the native UI thread.
        public static bool English { get; set; }

        public static string Text(string chinese, string english)
        {
            return English ? english : chinese;
        }
    }

    internal enum CaptureIcon { Select, Brush, Rectangle, Ellipse, Line, Arrow, Text, Swatch, StrokeWidth, Undo, Remove, Note, Pin, Cancel, Confirm, Plus }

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

    internal sealed class CaptureTagPicker : Panel
    {
        private static readonly Color FieldColor = Color.FromArgb(243, 248, 245);
        private static readonly Color Border = Color.FromArgb(117, 157, 139);
        private static readonly Color Highlight = Color.FromArgb(225, 240, 232);
        private readonly CaptureTag noTag = new CaptureTag { Name = CaptureLanguage.Text("无标签", "No tag") };
        private const int Gap = 8;
        private readonly Control overlay;
        private readonly TextBox input;
        private readonly CapturePanel popup;
        private readonly ListBox options;
        private readonly CaptureToolbar.IconButton add;
        private readonly Action<string> createTag;
        private readonly Action confirmCapture;
        private CaptureTag[] tags = new CaptureTag[0];
        private CaptureTag selected;
        private string status, creationError;
        private bool canCreate;
        private bool expanded;
        private bool keyboardSelection;

        public string TagId { get { return selected.Id; } }
        public bool HasFocus { get { return ContainsFocus || options.ContainsFocus; } }
        public bool IsCreating { get; private set; }

        public CaptureTagPicker(Control overlay, Font font, Rectangle bounds, Action<string> createTag, Action confirmCapture)
        {
            selected = noTag;
            this.overlay = overlay;
            this.createTag = createTag;
            this.confirmCapture = confirmCapture;
            Bounds = bounds;
            BackColor = Color.FromArgb(250, 252, 250);
            DoubleBuffered = true;
            TabStop = false;
            input = new TextBox
            {
                BorderStyle = BorderStyle.None, Font = font, MaxLength = 64, BackColor = FieldColor,
                ForeColor = CapturePanel.Ink, AccessibleName = CaptureLanguage.Text("搜索截图标签", "Search screenshot tags"),
                Location = new Point(10, (Height - font.Height) / 2), Width = Width - 44,
            };
            input.Enter += delegate { if (status == null) Open(); };
            input.MouseClick += delegate { if (status == null) Open(); };
            input.Leave += CloseAfterFocusChange;
            input.TextChanged += delegate
            {
                if (!expanded)
                    return;
                creationError = null;
                Filter();
            };
            input.PreviewKeyDown += (sender, args) =>
            {
                if (args.KeyCode == Keys.Up || args.KeyCode == Keys.Down)
                    args.IsInputKey = true;
            };
            input.KeyDown += HandleKeys;
            Controls.Add(input);

            add = new CaptureToolbar.IconButton(CaptureIcon.Plus, CaptureLanguage.Text("新建并选中标签", "Create and select tag"), Color.Empty, 0)
            {
                Bounds = new Rectangle(Width - 64, 2, 30, Height - 4),
                BackColor = FieldColor, Visible = false,
            };
            add.SetActive(true);
            add.Click += delegate { Create(); };
            add.Leave += CloseAfterFocusChange;
            Controls.Add(add);

            popup = new CapturePanel { AccessibleName = CaptureLanguage.Text("可选标签", "Available tags"), Visible = false };
            options = new ListBox
            {
                AccessibleName = CaptureLanguage.Text("可选标签", "Available tags"), BorderStyle = BorderStyle.None, Font = font, IntegralHeight = false,
                DrawMode = DrawMode.OwnerDrawFixed, ItemHeight = 28, BackColor = popup.BackColor,
                ForeColor = CapturePanel.Ink, TabStop = false,
            };
            options.DrawItem += DrawOption;
            options.MouseClick += (sender, args) =>
            {
                int index = options.IndexFromPoint(args.Location);
                if (args.Button == MouseButtons.Left && index >= 0)
                    Choose(index);
            };
            options.Leave += CloseAfterFocusChange;
            options.KeyDown += HandleKeys;
            popup.Controls.Add(options);
            overlay.Controls.Add(popup);
            VisibleChanged += delegate { if (!Visible) Close(); };
        }

        public void SetTags(CaptureTag[] values, string error)
        {
            tags = values ?? new CaptureTag[0];
            selected = Array.Find(tags, tag => tag.Id == selected.Id) ?? noTag;
            status = error;
            input.ReadOnly = status != null || IsCreating;
            bool resumeKeyboard = keyboardSelection && HasFocus && status == null;
            Close();
            if (resumeKeyboard)
                CycleTag(false);
        }

        private void Open()
        {
            if (expanded || status != null)
                return;
            input.Text = "";
            expanded = true;
            Filter();
            popup.Show();
            popup.BringToFront();
            Invalidate();
        }

        public bool Close()
        {
            bool wasExpanded = expanded;
            expanded = false;
            keyboardSelection = false;
            popup.Hide();
            canCreate = add.Visible = false;
            input.Width = Width - 44;
            input.Text = status ?? selected.Name;
            input.SelectionStart = 0;
            Invalidate();
            return wasExpanded;
        }

        private void CloseAfterFocusChange(object sender, EventArgs args)
        {
            if (expanded && IsHandleCreated && !Disposing)
                BeginInvoke((Action)delegate { if (!IsDisposed && !HasFocus) Close(); });
        }

        private void Filter()
        {
            string search = SearchKey(input.Text);
            options.BeginUpdate();
            options.Items.Clear();
            if (search.Length == 0)
                options.Items.Add(noTag);
            foreach (CaptureTag tag in tags)
            {
                string key = SearchKey(tag.Name);
                if (search.Length != 0 && String.Equals(key, search, StringComparison.OrdinalIgnoreCase))
                    options.Items.Insert(0, tag);
                else if (key.IndexOf(search, StringComparison.OrdinalIgnoreCase) >= 0)
                    options.Items.Add(tag);
            }
            canCreate = createTag != null && search.Length != 0 && options.Items.Count == 0;
            if (options.Items.Count == 0)
                options.Items.Add(IsCreating ? CaptureLanguage.Text("正在新建标签…", "Creating tag…") : creationError ??
                    (canCreate ? CaptureLanguage.Text("没有匹配的标签，可点击 ＋ 新建", "No matching tags. Select + to create one.") : CaptureLanguage.Text("没有匹配的标签", "No matching tags")));
            else
                options.SelectedIndex = search.Length == 0 ? options.Items.IndexOf(selected) : 0;
            options.EndUpdate();
            add.Visible = canCreate;
            add.Enabled = !IsCreating;
            input.Width = Width - (canCreate ? 72 : 44);
            PositionPopup();
        }

        private static string SearchKey(string text)
        {
            string normalized;
            try { normalized = text.Normalize(NormalizationForm.FormKC); }
            catch (ArgumentException) { normalized = text; }
            var result = new StringBuilder(normalized.Length);
            foreach (char character in normalized)
                if (!Char.IsWhiteSpace(character))
                    result.Append(character);
            return result.ToString();
        }

        private void Create()
        {
            if (!expanded || !canCreate || IsCreating)
                return;
            string name = input.Text.Trim();
            if (add.Focused)
                input.Focus();
            IsCreating = true;
            input.ReadOnly = true;
            creationError = null;
            Filter();
            createTag(name);
        }

        public void CompleteCreation(CaptureTag tag, string error)
        {
            if (!IsCreating)
                return;
            IsCreating = false;
            input.ReadOnly = status != null;
            if (tag != null)
            {
                if (!Array.Exists(tags, current => current.Id == tag.Id))
                {
                    var updated = new List<CaptureTag>(tags) { tag };
                    tags = updated.ToArray();
                }
                selected = tag;
                Close();
            }
            else if (expanded)
            {
                creationError = error;
                Filter();
            }
        }

        private void PositionPopup()
        {
            Point field = PointToScreen(Point.Empty);
            Rectangle screen = Screen.FromPoint(field).Bounds;
            int height = Math.Min(options.Items.Count, 6) * options.ItemHeight + 12;
            int y = field.Y + Height + 4;
            if (y + height > screen.Bottom - Gap)
                y = Math.Max(screen.Top + Gap, field.Y - height - 4);
            popup.Bounds = new Rectangle(overlay.PointToClient(new Point(field.X, y)), new Size(Width, height));
            options.Bounds = new Rectangle(6, 6, Width - 12, height - 12);
        }

        private void Choose(int index)
        {
            var option = options.Items[index] as CaptureTag;
            if (option == null)
                return;
            selected = option;
            input.Focus();
            Close();
        }

        public void CycleTag(bool reverse)
        {
            bool wasCycling = keyboardSelection;
            keyboardSelection = true;
            input.Focus();
            Open();
            if (!expanded || IsCreating || !(options.Items.Count > 0 && options.Items[0] is CaptureTag))
                return;
            int count = options.Items.Count;
            if (wasCycling)
                options.SelectedIndex = (options.SelectedIndex + (reverse ? -1 : 1) + count) % count;
            else
                options.SelectedIndex = reverse ? count - 1 : Math.Min(1, count - 1);
        }

        private void HandleKeys(object sender, KeyEventArgs args)
        {
            if (status != null)
                return;
            switch (args.KeyCode)
            {
                case Keys.Up:
                case Keys.Down:
                    Open();
                    int next = options.SelectedIndex + (args.KeyCode == Keys.Down ? 1 : -1);
                    options.SelectedIndex = Math.Max(0, Math.Min(options.Items.Count - 1, next));
                    break;
                case Keys.Enter:
                    if (!expanded)
                        Open();
                    else if (canCreate)
                        Create();
                    else if (options.SelectedIndex >= 0)
                    {
                        bool finish = keyboardSelection;
                        Choose(options.SelectedIndex);
                        if (finish)
                            confirmCapture();
                    }
                    break;
                case Keys.Escape:
                    if (!expanded)
                        return;
                    input.Focus();
                    Close();
                    break;
                default:
                    return;
            }
            args.SuppressKeyPress = true;
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if (keyboardSelection && (keyData == Keys.Tab || keyData == (Keys.Tab | Keys.Shift)))
            {
                CycleTag(keyData == (Keys.Tab | Keys.Shift));
                return true;
            }
            if (keyData == Keys.Enter || (keyData == Keys.Escape && expanded))
            {
                HandleKeys(this, new KeyEventArgs(keyData));
                return true;
            }
            return base.ProcessCmdKey(ref message, keyData);
        }

        protected override void OnMouseDown(MouseEventArgs args)
        {
            base.OnMouseDown(args);
            if (args.Button != MouseButtons.Left || status != null)
                return;
            if (expanded)
                Close();
            else
            {
                input.Focus();
                Open();
            }
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            base.OnPaint(args);
            var graphics = args.Graphics;
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            using (var field = CapturePanel.RoundedRectangle(new RectangleF(0.5f, 0.5f, Width - 1, Height - 1), 7))
            using (var fill = new SolidBrush(FieldColor))
            using (var outline = new Pen(expanded ? CapturePanel.Accent : Border))
            using (var arrow = new Pen(CapturePanel.Accent, 1.5f))
            {
                graphics.FillPath(fill, field);
                graphics.DrawPath(outline, field);
                int x = Width - 18, y = Height / 2;
                int direction = expanded ? -1 : 1;
                graphics.DrawLines(arrow, new[] { new Point(x - 4, y - direction * 2),
                    new Point(x, y + direction * 2), new Point(x + 4, y - direction * 2) });
            }
        }

        private void DrawOption(object sender, DrawItemEventArgs args)
        {
            if (args.Index < 0)
                return;
            bool active = (args.State & DrawItemState.Selected) != 0;
            object option = options.Items[args.Index];
            using (var fill = new SolidBrush(active ? Highlight : popup.BackColor))
                args.Graphics.FillRectangle(fill, args.Bounds);
            var textBounds = new Rectangle(args.Bounds.X + 8, args.Bounds.Y,
                args.Bounds.Width - 16, args.Bounds.Height);
            Color ink = active ? CapturePanel.Accent : option is CaptureTag ? CapturePanel.Ink : SystemColors.GrayText;
            TextRenderer.DrawText(args.Graphics, option.ToString(), input.Font, textBounds, ink,
                TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        }
    }

    internal sealed class CaptureToolbar : CapturePanel
    {
        private const int PaddingX = 8;
        private const int PaddingY = 6;
        private const int ButtonGap = 5;
        private const int SeparatorWidth = 16;
        private readonly int buttonHeight;
        private readonly List<int> separators = new List<int>();
        private readonly ToolTip help = new ToolTip
        {
            InitialDelay = 550, ReshowDelay = 550, AutoPopDelay = 2400, ShowAlways = true,
        };
        private readonly Timer focusDelay = new Timer { Interval = 550 };
        private IconButton helpTarget;
        private int nextX = PaddingX;
        private bool followsButton;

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
            if (followsButton)
                nextX += ButtonGap;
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
            followsButton = true;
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
            followsButton = false;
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
                AccessibleDescription = value ? CaptureLanguage.Text("已选中", "Selected") : null;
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
                    case CaptureIcon.Plus:
                        graphics.DrawLine(pen, 3, 8, 13, 8);
                        graphics.DrawLine(pen, 8, 3, 8, 13);
                        break;
                }
            }
        }
    }
}
