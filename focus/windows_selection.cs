using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    internal sealed class SelectionOverlay : Form
    {
        private const int FramePadding = 10;
        private const int HandleSize = 7;
        private const int Gap = 8;
        private const float DefaultInkWidth = 3.5f;
        private static readonly Color Accent = Color.FromArgb(156, 218, 184);
        private static readonly Color ShadeTint = Color.FromArgb(138, 18, 30, 25);
        private static readonly Color PanelInk = Color.FromArgb(25, 58, 44);
        private static readonly Color DefaultInk = Color.FromArgb(235, 78, 69);
        private static readonly KeyValuePair<string, Color>[] InkColors =
        {
            new KeyValuePair<string, Color>("红色", DefaultInk),
            new KeyValuePair<string, Color>("黄色", Color.FromArgb(230, 165, 42)),
            new KeyValuePair<string, Color>("绿色", Color.FromArgb(41, 154, 106)),
            new KeyValuePair<string, Color>("蓝色", Color.FromArgb(53, 123, 223)),
            new KeyValuePair<string, Color>("白色", Color.White),
            new KeyValuePair<string, Color>("黑色", Color.FromArgb(36, 42, 39)),
        };

        private static readonly float[] InkWidths = { 2f, DefaultInkWidth, 6f };

        [Flags]
        private enum Edge { None = 0, Left = 1, Right = 2, Top = 4, Bottom = 8 }
        private enum Gesture { None, Select, Move, Resize, Annotate }
        private enum Tool { Selection, Brush, Rectangle, Ellipse, Arrow, Text }
        private enum ToolbarPanel { None, Annotation, Note }

        private readonly Rectangle desktop;
        private readonly Bitmap snapshot;
        private readonly PreviewSurface clearSurface;
        private readonly PreviewSurface shadedSurface;
        private readonly Font badgeFont = new Font("Segoe UI", 9);
        private readonly Font markFont = new Font("Microsoft YaHei UI", 13);
        private readonly Pen framePen = new Pen(Accent, 2);
        private readonly SolidBrush handleBrush = new SolidBrush(Accent);
        private readonly SolidBrush badgeBrush = new SolidBrush(PanelInk);
        private readonly Pen inkPen = new Pen(DefaultInk, DefaultInkWidth)
        {
            StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round,
        };
        private readonly Pen arrowPen = new Pen(DefaultInk, DefaultInkWidth);
        private readonly CaptureToolbar toolbar;
        private readonly CaptureToolbar annotationPanel;
        private readonly Dictionary<Tool, CaptureToolbar.IconButton> toolButtons =
            new Dictionary<Tool, CaptureToolbar.IconButton>();
        private readonly Dictionary<Color, CaptureToolbar.IconButton> swatches =
            new Dictionary<Color, CaptureToolbar.IconButton>();
        private readonly Dictionary<float, CaptureToolbar.IconButton> widthButtons =
            new Dictionary<float, CaptureToolbar.IconButton>();
        private readonly CaptureToolbar.IconButton undoButton;
        private readonly CaptureToolbar.IconButton noteButton;
        private readonly CaptureToolbar.IconButton pinButton;
        private readonly CaptureToolbar.IconButton confirmButton;
        private readonly CapturePanel notePanel;
        private readonly TextBox noteInput;
        private readonly Font noteFont = new Font("Microsoft YaHei UI", 10);
        private readonly Font noteLabelFont = new Font("Microsoft YaHei UI", 9, FontStyle.Bold);
        private readonly List<Annotation> annotations = new List<Annotation>();
        private Rectangle gestureOrigin;
        private Point start;
        private Gesture gesture;
        private Edge edges;
        private Tool tool;
        private Color inkColor = DefaultInk;
        private float inkWidth = DefaultInkWidth;
        private bool moved;
        private bool selected;
        private ToolbarPanel openPanel;
        private Annotation stroke;
        private AnnotationTextBox textInput;
        private Rectangle textBounds;

        public Rectangle Selection { get; private set; }
        public bool Pin { get; private set; }
        public string Note { get { return noteInput.Text; } }

        public SelectionOverlay(Rectangle desktop, Bitmap snapshot)
        {
            this.desktop = desktop;
            this.snapshot = snapshot;
            Selection = MonitorArea(Cursor.Position);
            clearSurface = new PreviewSurface(snapshot);
            try
            {
                using (var shaded = snapshot.Clone(new Rectangle(Point.Empty, snapshot.Size), PixelFormat.Format24bppRgb))
                {
                    using (Graphics graphics = Graphics.FromImage(shaded))
                    using (var shade = new SolidBrush(ShadeTint))
                        graphics.FillRectangle(shade, new Rectangle(Point.Empty, shaded.Size));
                    shadedSurface = new PreviewSurface(shaded);
                }
            }
            catch
            {
                clearSurface.Dispose();
                throw;
            }

            Text = "Focus Time 截图";
            AccessibleName = "截图选区";
            StartPosition = FormStartPosition.Manual;
            FormBorderStyle = FormBorderStyle.None;
            AutoScaleMode = AutoScaleMode.None;
            ShowInTaskbar = false;
            TopMost = true;
            Cursor = Cursors.Cross;
            Bounds = desktop;
            SetStyle(ControlStyles.Opaque | ControlStyles.OptimizedDoubleBuffer | ControlStyles.StandardClick, true);

            using (var arrowhead = new AdjustableArrowCap(4, 5))
                arrowPen.CustomEndCap = arrowhead;

            toolbar = new CaptureToolbar(PaintPanelBackdrop, "截图工具栏", 44);
            AddTool(Tool.Brush, CaptureIcon.Brush, "画笔");
            AddTool(Tool.Rectangle, CaptureIcon.Rectangle, "矩形");
            AddTool(Tool.Ellipse, CaptureIcon.Ellipse, "椭圆");
            AddTool(Tool.Arrow, CaptureIcon.Arrow, "箭头");
            AddTool(Tool.Text, CaptureIcon.Text, "文字");
            toolbar.AddSeparator();
            undoButton = toolbar.AddButton(CaptureIcon.Undo, "撤销", Undo);
            undoButton.Enabled = false;
            noteButton = toolbar.AddButton(CaptureIcon.Note, "截图备注", ToggleNote);
            pinButton = toolbar.AddButton(CaptureIcon.Pin, "完成后置顶", TogglePin);
            toolbar.AddSeparator();
            toolbar.AddButton(CaptureIcon.Cancel, "取消", () => DialogResult = DialogResult.Cancel);
            confirmButton = toolbar.AddButton(CaptureIcon.Confirm, "完成", Confirm);
            Controls.Add(toolbar);

            annotationPanel = new CaptureToolbar(PaintPanelBackdrop, "标注颜色和笔画粗细", 34);
            foreach (var entry in InkColors)
            {
                Color color = entry.Value;
                swatches.Add(color, annotationPanel.AddButton(CaptureIcon.Swatch, entry.Key,
                    () => SelectColor(color), width: 30, swatch: color));
            }
            swatches[inkColor].SetActive(true);
            annotationPanel.AddSeparator();
            foreach (float width in InkWidths)
            {
                float choice = width;
                string label = "笔画粗细 " + choice.ToString("0.#", System.Globalization.CultureInfo.InvariantCulture) + " 像素";
                widthButtons.Add(choice, annotationPanel.AddButton(CaptureIcon.StrokeWidth, label,
                    () => SelectWidth(choice), width: 32, strokeWidth: choice));
            }
            widthButtons[inkWidth].SetActive(true);
            Controls.Add(annotationPanel);

            notePanel = new CapturePanel(PaintPanelBackdrop)
            {
                AccessibleName = "截图备注", Size = new Size(toolbar.Width, 117), Visible = false,
            };
            var noteLabel = new Label
            {
                Text = "截图备注", Font = noteLabelFont, AutoSize = true, Location = new Point(12, 9),
            };
            noteInput = new TextBox
            {
                Location = new Point(12, 32), Size = new Size(notePanel.Width - 24, 71),
                Font = noteFont, BackColor = notePanel.BackColor, ForeColor = CapturePanel.Ink,
                Multiline = true, AcceptsReturn = true, ScrollBars = ScrollBars.Vertical,
                BorderStyle = BorderStyle.None, MaxLength = 2000, AccessibleName = "截图备注",
            };
            notePanel.Controls.Add(noteLabel);
            notePanel.Controls.Add(noteInput);
            Controls.Add(notePanel);
        }

        private void AddTool(Tool value, CaptureIcon icon, string label)
        {
            toolButtons.Add(value, toolbar.AddButton(icon, label, () => SelectTool(value)));
        }

        protected override void OnShown(EventArgs args)
        {
            base.OnShown(args);
            Activate();
        }

        protected override void WndProc(ref Message message)
        {
            const int WmCtlColorEdit = 0x0133;
            if (message.Msg == WmCtlColorEdit && textInput != null && textInput.IsHandleCreated &&
                message.LParam == textInput.Handle)
            {
                message.Result = textInput.PaintColors(message.WParam);
                return;
            }
            base.WndProc(ref message);
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            Graphics graphics = args.Graphics;
            Rectangle clip = Rectangle.Intersect(args.ClipRectangle, ClientRectangle);
            Rectangle clear = Rectangle.Intersect(clip, Selection);
            // Copy cached pixels at native resolution before GDI+ draws the frame and annotations.
            IntPtr target = graphics.GetHdc();
            try
            {
                if (clear.Width == 0 || clear.Height == 0)
                    shadedSurface.Copy(target, clip);
                else
                {
                    shadedSurface.Copy(target, Rectangle.FromLTRB(clip.Left, clip.Top, clip.Right, clear.Top));
                    shadedSurface.Copy(target, Rectangle.FromLTRB(clip.Left, clear.Bottom, clip.Right, clip.Bottom));
                    shadedSurface.Copy(target, Rectangle.FromLTRB(clip.Left, clear.Top, clear.Left, clear.Bottom));
                    shadedSurface.Copy(target, Rectangle.FromLTRB(clear.Right, clear.Top, clip.Right, clear.Bottom));
                    clearSurface.Copy(target, clear);
                }
            }
            finally
            {
                graphics.ReleaseHdc(target);
            }

            PaintSelectionDetails(graphics, clip, clear);
        }

        private void PaintPanelBackdrop(Graphics graphics, Rectangle clip, Point origin)
        {
            // Keep the floating surface and its backing pixels in the same GDI+ paint pass.
            Rectangle source = clip;
            source.Offset(origin);
            GraphicsState state = graphics.Save();
            graphics.InterpolationMode = InterpolationMode.NearestNeighbor;
            graphics.PixelOffsetMode = PixelOffsetMode.Half;
            graphics.DrawImage(snapshot, clip, source, GraphicsUnit.Pixel);
            graphics.Restore(state);

            Rectangle clear = Selection;
            clear.Offset(-origin.X, -origin.Y);
            if (!clear.Contains(clip))
            {
                using (var shaded = new Region(clip))
                using (var shade = new SolidBrush(ShadeTint))
                {
                    shaded.Exclude(clear);
                    graphics.FillRegion(shade, shaded);
                }
            }

            state = graphics.Save();
            graphics.TranslateTransform(-origin.X, -origin.Y);
            PaintSelectionDetails(graphics, source, Rectangle.Intersect(source, Selection));
            graphics.Restore(state);
        }

        private void PaintSelectionDetails(Graphics graphics, Rectangle clip, Rectangle clear)
        {
            if ((annotations.Count != 0 || stroke != null) && !clear.IsEmpty)
            {
                var state = graphics.Save();
                graphics.SetClip(clear, CombineMode.Intersect);
                PaintAnnotations(graphics);
                graphics.Restore(state);
            }
            if (Selection.Width > 2 && Selection.Height > 2)
                graphics.DrawRectangle(framePen, Selection.Left + 1, Selection.Top + 1,
                    Selection.Width - 2, Selection.Height - 2);
            if (selected && !moved)
            {
                foreach (Point anchor in HandleAnchors(Selection))
                    graphics.FillRectangle(handleBrush, HandleRectangle(Selection, anchor));
            }
            if (selected || moved)
            {
                Rectangle badge = Badge(Selection);
                if (badge.IntersectsWith(clip))
                {
                    graphics.FillRectangle(badgeBrush, badge);
                    TextRenderer.DrawText(graphics, Selection.Width + " × " + Selection.Height, badgeFont, badge,
                        Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                        TextFormatFlags.PreserveGraphicsTranslateTransform);
                }
            }
        }

        private void PaintAnnotations(Graphics graphics)
        {
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            foreach (Annotation annotation in annotations)
                annotation.Paint(graphics, inkPen, arrowPen, markFont);
            if (stroke != null)
                stroke.Paint(graphics, inkPen, arrowPen, markFont);
        }

        public Bitmap RenderSelection()
        {
            Bitmap image = snapshot.Clone(Selection, PixelFormat.Format24bppRgb);
            try
            {
                using (Graphics graphics = Graphics.FromImage(image))
                {
                    graphics.TranslateTransform(-Selection.X, -Selection.Y);
                    PaintAnnotations(graphics);
                }
                return image;
            }
            catch
            {
                image.Dispose();
                throw;
            }
        }

        protected override void OnMouseDown(MouseEventArgs args)
        {
            base.OnMouseDown(args);
            if (args.Button != MouseButtons.Left)
                return;
            FinishText(true);
            ActiveControl = null;
            start = args.Location;
            gestureOrigin = Selection;
            edges = selected ? HitEdges(start) : Edge.None;
            moved = false;

            if (edges != Edge.None)
                gesture = Gesture.Resize;
            else if (!selected || !Selection.Contains(start))
                gesture = Gesture.Select;
            else if (tool == Tool.Text)
            {
                StartText(start);
                return;
            }
            else if (tool == Tool.Selection)
                gesture = Gesture.Move;
            else
            {
                gesture = Gesture.Annotate;
                stroke = new Annotation(tool, inkColor, inkWidth, start);
                Invalidate(stroke.Bounds);
            }
            Capture = true;
        }

        protected override void OnMouseMove(MouseEventArgs args)
        {
            base.OnMouseMove(args);
            if (gesture == Gesture.None)
                UpdateCursor(args.Location);
            else
                MovePointer(args.Location);
        }

        private void MovePointer(Point location)
        {
            if (gesture == Gesture.Annotate)
            {
                Rectangle dirty = stroke.MoveTo(Clamp(location, Selection));
                if (!dirty.IsEmpty)
                    Invalidate(dirty);
                return;
            }
            if (!moved)
            {
                Size threshold = SystemInformation.DragSize;
                if (Math.Abs(location.X - start.X) <= Math.Max(1, threshold.Width / 2) &&
                    Math.Abs(location.Y - start.Y) <= Math.Max(1, threshold.Height / 2))
                    return;
                moved = true;
                toolbar.Hide();
                annotationPanel.Hide();
                notePanel.Hide();
                InvalidateFrame(Selection);
            }

            switch (gesture)
            {
                case Gesture.Select:
                    Point end = Clamp(location, ClientRectangle);
                    SetSelection(Rectangle.FromLTRB(Math.Min(start.X, end.X), Math.Min(start.Y, end.Y),
                        Math.Max(Math.Min(start.X, end.X) + 1, Math.Max(start.X, end.X)),
                        Math.Max(Math.Min(start.Y, end.Y) + 1, Math.Max(start.Y, end.Y))));
                    break;
                case Gesture.Move:
                    var box = gestureOrigin;
                    box.Location = new Point(
                        Bound(box.X + location.X - start.X, 0, ClientSize.Width - box.Width),
                        Bound(box.Y + location.Y - start.Y, 0, ClientSize.Height - box.Height));
                    SetSelection(box);
                    break;
                case Gesture.Resize:
                    SetSelection(ResizeSelection(location));
                    break;
            }
        }

        protected override void OnMouseUp(MouseEventArgs args)
        {
            base.OnMouseUp(args);
            if (args.Button != MouseButtons.Left || gesture == Gesture.None)
                return;
            MovePointer(args.Location);
            if (stroke != null)
            {
                if (stroke.HasContent)
                    annotations.Add(stroke);
                else
                    stroke.Dispose();
                stroke = null;
            }
            gesture = Gesture.None;
            moved = false;
            selected = true;
            Capture = false;
            InvalidateFrame(Selection);
            ShowToolbar();
            UpdateCursor(args.Location);
        }

        protected override void OnMouseCaptureChanged(EventArgs args)
        {
            base.OnMouseCaptureChanged(args);
            if (Capture || gesture == Gesture.None)
                return;
            if (stroke != null)
            {
                Invalidate(stroke.Bounds);
                stroke.Dispose();
                stroke = null;
            }
            gesture = Gesture.None;
            moved = false;
            SetSelection(gestureOrigin);
            InvalidateFrame(Selection);
            if (selected)
                ShowToolbar();
        }

        private Rectangle ResizeSelection(Point location)
        {
            Rectangle original = gestureOrigin;
            int dx = location.X - start.X, dy = location.Y - start.Y;
            int minWidth = Math.Min(original.Width, 2 * FramePadding);
            int minHeight = Math.Min(original.Height, 2 * FramePadding);
            return Rectangle.FromLTRB(
                (edges & Edge.Left) != 0 ? Bound(original.Left + dx, 0, original.Right - minWidth) : original.Left,
                (edges & Edge.Top) != 0 ? Bound(original.Top + dy, 0, original.Bottom - minHeight) : original.Top,
                (edges & Edge.Right) != 0 ? Bound(original.Right + dx, original.Left + minWidth, ClientSize.Width) : original.Right,
                (edges & Edge.Bottom) != 0 ? Bound(original.Bottom + dy, original.Top + minHeight, ClientSize.Height) : original.Bottom);
        }

        private Edge HitEdges(Point point)
        {
            if (!Rectangle.Inflate(Selection, FramePadding, FramePadding).Contains(point))
                return Edge.None;
            int left = Math.Abs(point.X - Selection.Left);
            int right = Math.Abs(point.X - (Selection.Right - 1));
            int top = Math.Abs(point.Y - Selection.Top);
            int bottom = Math.Abs(point.Y - (Selection.Bottom - 1));
            Edge horizontal = Math.Min(left, right) > FramePadding ? Edge.None : left <= right ? Edge.Left : Edge.Right;
            Edge vertical = Math.Min(top, bottom) > FramePadding ? Edge.None : top <= bottom ? Edge.Top : Edge.Bottom;
            return horizontal | vertical;
        }

        private void UpdateCursor(Point point)
        {
            Edge edge = selected ? HitEdges(point) : Edge.None;
            switch (edge)
            {
                case Edge.Left: case Edge.Right:
                    Cursor = Cursors.SizeWE; break;
                case Edge.Top: case Edge.Bottom:
                    Cursor = Cursors.SizeNS; break;
                case Edge.Left | Edge.Top: case Edge.Right | Edge.Bottom:
                    Cursor = Cursors.SizeNWSE; break;
                case Edge.Right | Edge.Top: case Edge.Left | Edge.Bottom:
                    Cursor = Cursors.SizeNESW; break;
                default:
                    Cursor = !selected || !Selection.Contains(point) || tool != Tool.Selection && tool != Tool.Text
                        ? Cursors.Cross : tool == Tool.Text ? Cursors.IBeam : Cursors.SizeAll;
                    break;
            }
        }

        private void SetSelection(Rectangle next)
        {
            if (next == Selection)
                return;
            using (var dirty = new Region(Selection))
            {
                dirty.Xor(next);
                AddFrame(dirty, Selection);
                AddFrame(dirty, next);
                Selection = next;
                Invalidate(dirty);
            }
        }

        private void InvalidateFrame(Rectangle selection)
        {
            using (var dirty = new Region(Rectangle.Empty))
            {
                AddFrame(dirty, selection);
                Invalidate(dirty);
            }
        }

        private void AddFrame(Region dirty, Rectangle area)
        {
            int padding = FramePadding;
            dirty.Union(Rectangle.FromLTRB(area.Left - padding, area.Top - padding, area.Right + padding, area.Top + padding));
            dirty.Union(Rectangle.FromLTRB(area.Left - padding, area.Bottom - padding, area.Right + padding, area.Bottom + padding));
            dirty.Union(Rectangle.FromLTRB(area.Left - padding, area.Top, area.Left + padding, area.Bottom));
            dirty.Union(Rectangle.FromLTRB(area.Right - padding, area.Top, area.Right + padding, area.Bottom));
            dirty.Union(Badge(area));
        }

        private Rectangle Badge(Rectangle area)
        {
            const int width = 124, height = 24;
            int left = Bound(area.Left, 0, ClientSize.Width - width);
            int top = area.Top >= height + Gap ? area.Top - height - Gap : area.Top + Gap;
            return new Rectangle(left, top, width, height);
        }

        private static IEnumerable<Point> HandleAnchors(Rectangle area)
        {
            int l = area.Left, r = area.Right - 1, t = area.Top, b = area.Bottom - 1;
            int x = l + area.Width / 2, y = t + area.Height / 2;
            return new[] { new Point(l,t), new Point(x,t), new Point(r,t), new Point(l,y),
                new Point(r,y), new Point(l,b), new Point(x,b), new Point(r,b) };
        }

        private static Rectangle HandleRectangle(Rectangle selection, Point anchor)
        {
            int width = Math.Min(HandleSize, selection.Width);
            int height = Math.Min(HandleSize, selection.Height);
            return new Rectangle(
                Bound(anchor.X - width / 2, selection.Left, selection.Right - width),
                Bound(anchor.Y - height / 2, selection.Top, selection.Bottom - height),
                width, height);
        }

        private void ShowToolbar()
        {
            Rectangle display = MonitorArea(new Point(desktop.Left + Selection.Right - 1,
                desktop.Top + Selection.Bottom - 1));
            Control panel = openPanel == ToolbarPanel.Annotation ? annotationPanel :
                openPanel == ToolbarPanel.Note ? notePanel : null;
            int height = toolbar.Height + (panel == null ? 0 : Gap + panel.Height);
            toolbar.Location = ToolbarLocation(Selection, display, new Size(toolbar.Width, height));
            toolbar.Visible = true;
            if (panel != null)
                panel.Location = new Point(toolbar.Left, toolbar.Bottom + Gap);
            annotationPanel.Visible = panel == annotationPanel;
            notePanel.Visible = panel == notePanel;
            undoButton.Enabled = annotations.Count != 0;
        }

        private Rectangle MonitorArea(Point screenPoint)
        {
            Rectangle area = Rectangle.Intersect(Screen.FromPoint(screenPoint).Bounds, desktop);
            area.Offset(-desktop.Left, -desktop.Top);
            return area;
        }

        private static Point ToolbarLocation(Rectangle selection, Rectangle display, Size block)
        {
            int x = Bound(selection.Right - block.Width, display.Left + Gap, display.Right - block.Width - Gap);
            int top = display.Top + Gap;
            int bottom = display.Bottom - block.Height - Gap;
            int y = selection.Bottom + Gap;
            if (y > bottom)
            {
                y = selection.Top - block.Height - Gap;
                if (y < top)
                    y = bottom;
            }
            return new Point(x, Bound(y, top, bottom));
        }

        private void SelectTool(Tool next)
        {
            FinishText(true);
            if (tool != Tool.Selection)
                toolButtons[tool].SetActive(false);
            tool = tool == next && openPanel == ToolbarPanel.Annotation ? Tool.Selection : next;
            if (tool != Tool.Selection)
                toolButtons[tool].SetActive(true);
            SetToolbarPanel(tool == Tool.Selection ? ToolbarPanel.None : ToolbarPanel.Annotation);
            UpdateCursor(PointToClient(Cursor.Position));
        }

        private void SelectColor(Color color)
        {
            FinishText(true);
            swatches[inkColor].SetActive(false);
            inkColor = color;
            swatches[inkColor].SetActive(true);
        }

        private void SelectWidth(float width)
        {
            FinishText(true);
            widthButtons[inkWidth].SetActive(false);
            inkWidth = width;
            widthButtons[inkWidth].SetActive(true);
        }

        private void ToggleNote()
        {
            FinishText(true);
            SetToolbarPanel(openPanel == ToolbarPanel.Note ? ToolbarPanel.None : ToolbarPanel.Note);
            if (openPanel == ToolbarPanel.Note)
                noteInput.Focus();
        }

        private void SetToolbarPanel(ToolbarPanel panel)
        {
            openPanel = panel;
            noteButton.SetActive(panel == ToolbarPanel.Note);
            ShowToolbar();
        }

        private void TogglePin()
        {
            FinishText(true);
            Pin = !Pin;
            pinButton.SetActive(Pin);
        }

        private void StartText(Point point)
        {
            int width = Math.Min(248, Selection.Width);
            int x = Bound(point.X, Selection.Left, Selection.Right - width);
            var input = new AnnotationTextBox
            {
                Font = markFont, MaxLength = 160, Width = width, ForeColor = inkColor,
                BorderStyle = BorderStyle.None, AccessibleName = "截图文字",
            };
            int y = Bound(point.Y, Selection.Top, Math.Max(Selection.Top, Selection.Bottom - input.PreferredHeight));
            textBounds = Rectangle.FromLTRB(x, y, Selection.Right, Selection.Bottom);
            input.Location = new Point(x, y);
            try
            {
                using (var pixels = new Bitmap(input.Width, input.Height, PixelFormat.Format24bppRgb))
                {
                    using (Graphics graphics = Graphics.FromImage(pixels))
                        PaintPanelBackdrop(graphics, new Rectangle(Point.Empty, pixels.Size), input.Location);
                    input.SetBackdrop(pixels);
                }
            }
            catch
            {
                input.Dispose();
                throw;
            }
            textInput = input;
            Controls.Add(input);
            input.BringToFront();
            input.Focus();
        }

        private void FinishText(bool keep)
        {
            if (textInput == null)
                return;
            TextBox input = textInput;
            textInput = null;
            string value = input.Text.Trim();
            if (keep && value.Length != 0)
            {
                annotations.Add(new Annotation(value, inkColor, textBounds));
                Invalidate(textBounds);
            }
            Controls.Remove(input);
            input.Dispose();
            undoButton.Enabled = annotations.Count != 0;
        }

        private void Undo()
        {
            FinishText(true);
            if (annotations.Count == 0)
                return;
            Annotation annotation = annotations[annotations.Count - 1];
            annotations.RemoveAt(annotations.Count - 1);
            Invalidate(annotation.Bounds);
            annotation.Dispose();
            undoButton.Enabled = annotations.Count != 0;
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if (keyData == Keys.Enter)
            {
                if (textInput != null && textInput.Focused)
                {
                    FinishText(true);
                    return true;
                }
                if (confirmButton.Focused)
                    confirmButton.PerformClick();
                if (!noteInput.Focused)
                    return true;
            }
            if (keyData == Keys.Escape)
            {
                if (textInput != null)
                    FinishText(false);
                else
                    DialogResult = DialogResult.Cancel;
                return true;
            }
            if (keyData == (Keys.Control | Keys.Z) && textInput == null && !noteInput.Focused)
            {
                Undo();
                return true;
            }
            return base.ProcessCmdKey(ref message, keyData);
        }

        private void Confirm()
        {
            if (!selected || gesture != Gesture.None)
                return;
            FinishText(true);
            DialogResult = DialogResult.OK;
        }

        private static int Bound(int value, int min, int max)
        {
            return Math.Max(min, Math.Min(value, max));
        }

        private static Point Clamp(Point point, Rectangle area)
        {
            return new Point(Bound(point.X, area.Left, area.Right - 1),
                Bound(point.Y, area.Top, area.Bottom - 1));
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                if (stroke != null)
                    stroke.Dispose();
                foreach (Annotation annotation in annotations)
                    annotation.Dispose();
                clearSurface.Dispose();
                shadedSurface.Dispose();
                badgeFont.Dispose();
                markFont.Dispose();
                framePen.Dispose();
                handleBrush.Dispose();
                badgeBrush.Dispose();
                inkPen.Dispose();
                arrowPen.Dispose();
                noteFont.Dispose();
                noteLabelFont.Dispose();
            }
            base.Dispose(disposing);
        }

        private sealed class AnnotationTextBox : TextBox
        {
            private const int WmImeStartComposition = 0x010D;
            private const int WmImeEndComposition = 0x010E;
            private const int WmKillFocus = 0x0008;
            private const int Transparent = 1;
            private IntPtr backdrop;
            private bool composing;

            public void SetBackdrop(Bitmap pixels)
            {
                IntPtr bitmap = pixels.GetHbitmap();
                try
                {
                    backdrop = CreatePatternBrush(bitmap);
                    if (backdrop == IntPtr.Zero)
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                }
                finally
                {
                    DeleteObject(bitmap);
                }
            }

            public IntPtr PaintColors(IntPtr graphics)
            {
                // The native EDIT repaints the captured pixels when text moves or is deleted.
                SetTextColor(graphics, ColorTranslator.ToWin32(ForeColor));
                SetBkMode(graphics, Transparent);
                SetBrushOrgEx(graphics, 0, 0, IntPtr.Zero);
                return backdrop;
            }

            private bool ImeOwns(Keys keyData)
            {
                return composing && (keyData == Keys.Enter || keyData == Keys.Escape);
            }

            protected override bool ProcessCmdKey(ref Message message, Keys keyData)
            {
                return !ImeOwns(keyData) && base.ProcessCmdKey(ref message, keyData);
            }

            protected override bool IsInputKey(Keys keyData)
            {
                return ImeOwns(keyData) || base.IsInputKey(keyData);
            }

            protected override void WndProc(ref Message message)
            {
                if (message.Msg == WmImeStartComposition)
                    composing = true;
                base.WndProc(ref message);
                if (message.Msg == WmImeEndComposition || message.Msg == WmKillFocus)
                    composing = false;
            }

            protected override void Dispose(bool disposing)
            {
                base.Dispose(disposing);
                if (disposing && backdrop != IntPtr.Zero)
                {
                    DeleteObject(backdrop);
                    backdrop = IntPtr.Zero;
                }
            }

            [DllImport("gdi32.dll", SetLastError = true)]
            private static extern IntPtr CreatePatternBrush(IntPtr bitmap);
            [DllImport("gdi32.dll")]
            private static extern bool DeleteObject(IntPtr handle);
            [DllImport("gdi32.dll")]
            private static extern int SetTextColor(IntPtr graphics, int color);
            [DllImport("gdi32.dll")]
            private static extern int SetBkMode(IntPtr graphics, int mode);
            [DllImport("gdi32.dll")]
            private static extern bool SetBrushOrgEx(IntPtr graphics, int x, int y, IntPtr previous);
        }

        private sealed class Annotation : IDisposable
        {
            private readonly Tool tool;
            private readonly Color color;
            private readonly float width;
            private readonly GraphicsPath path;
            private readonly Point origin;
            private readonly string text;
            private readonly Rectangle textArea;
            private Point endpoint;

            public Annotation(Tool tool, Color color, float width, Point point)
            {
                this.tool = tool;
                this.color = color;
                this.width = width;
                origin = endpoint = point;
                if (tool == Tool.Brush)
                    path = new GraphicsPath();
            }

            public Annotation(string text, Color color, Rectangle area)
            {
                tool = Tool.Text;
                this.text = text;
                this.color = color;
                textArea = area;
            }

            public bool HasContent
            {
                get { return tool == Tool.Brush || origin != endpoint; }
            }

            private int StrokePadding
            {
                get { return (int)Math.Ceiling(width * (tool == Tool.Arrow ? 5 : 0.5f)) + 2; }
            }

            public Rectangle Bounds
            {
                get
                {
                    if (tool == Tool.Text)
                        return textArea;
                    Rectangle bounds = path != null && path.PointCount != 0 ?
                        Rectangle.Ceiling(path.GetBounds()) : Between(origin, endpoint);
                    return Rectangle.Inflate(bounds, StrokePadding, StrokePadding);
                }
            }

            public Rectangle MoveTo(Point point)
            {
                if (point == endpoint)
                    return Rectangle.Empty;
                if (path != null)
                {
                    path.AddLine(endpoint, point);
                    Rectangle dirty = Rectangle.Inflate(Between(endpoint, point), StrokePadding, StrokePadding);
                    endpoint = point;
                    return dirty;
                }
                Rectangle previous = Bounds;
                endpoint = point;
                return Rectangle.Union(previous, Bounds);
            }

            public void Paint(Graphics graphics, Pen pen, Pen arrow, Font font)
            {
                if (tool != Tool.Text)
                {
                    pen = tool == Tool.Arrow ? arrow : pen;
                    pen.Color = color;
                    pen.Width = width;
                }
                switch (tool)
                {
                    case Tool.Brush:
                        if (path.PointCount != 0)
                            graphics.DrawPath(pen, path);
                        else
                        {
                            using (var brush = new SolidBrush(color))
                                graphics.FillEllipse(brush, origin.X - width / 2, origin.Y - width / 2, width, width);
                        }
                        break;
                    case Tool.Rectangle:
                    case Tool.Ellipse:
                        if (!HasContent)
                            break;
                        Rectangle shape = Between(origin, endpoint);
                        shape.Width--;
                        shape.Height--;
                        if (shape.Width == 0 || shape.Height == 0)
                            graphics.DrawLine(pen, origin, endpoint);
                        else if (tool == Tool.Rectangle)
                            graphics.DrawRectangle(pen, shape);
                        else
                            graphics.DrawEllipse(pen, shape);
                        break;
                    case Tool.Arrow:
                        if (HasContent)
                            graphics.DrawLine(pen, origin, endpoint);
                        break;
                    case Tool.Text:
                        Color shadow = color.GetBrightness() < 0.25f
                            ? Color.FromArgb(224, Color.White) : Color.FromArgb(208, Color.Black);
                        using (var outline = new SolidBrush(shadow))
                        using (var ink = new SolidBrush(color))
                        {
                            var inset = new RectangleF(textArea.X + 1, textArea.Y + 1, textArea.Width, textArea.Height);
                            graphics.DrawString(text, font, outline, inset);
                            graphics.DrawString(text, font, ink, textArea);
                        }
                        break;
                }
            }

            private static Rectangle Between(Point first, Point second)
            {
                return Rectangle.FromLTRB(Math.Min(first.X, second.X), Math.Min(first.Y, second.Y),
                    Math.Max(first.X, second.X) + 1, Math.Max(first.Y, second.Y) + 1);
            }

            public void Dispose()
            {
                if (path != null)
                    path.Dispose();
            }
        }
    }

    internal sealed class PreviewSurface : IDisposable
    {
        private readonly IntPtr context;
        private readonly IntPtr bitmap;
        private readonly IntPtr previous;

        public PreviewSurface(Bitmap image)
        {
            context = CreateCompatibleDC(IntPtr.Zero);
            if (context == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            try
            {
                bitmap = image.GetHbitmap();
                previous = SelectObject(context, bitmap);
                if (previous == IntPtr.Zero || previous == new IntPtr(-1))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
            }
            catch
            {
                if (bitmap != IntPtr.Zero)
                    DeleteObject(bitmap);
                DeleteDC(context);
                throw;
            }
        }

        public void Copy(IntPtr target, Rectangle bounds)
        {
            if (bounds.Width > 0 && bounds.Height > 0 &&
                !BitBlt(target, bounds.X, bounds.Y, bounds.Width, bounds.Height,
                    context, bounds.X, bounds.Y, 0x00CC0020)) // SRCCOPY
                throw new Win32Exception(Marshal.GetLastWin32Error());
        }

        public void Dispose()
        {
            SelectObject(context, previous);
            DeleteObject(bitmap);
            DeleteDC(context);
        }

        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern IntPtr CreateCompatibleDC(IntPtr source);
        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern IntPtr SelectObject(IntPtr context, IntPtr value);
        [DllImport("gdi32.dll")]
        private static extern bool DeleteObject(IntPtr value);
        [DllImport("gdi32.dll")]
        private static extern bool DeleteDC(IntPtr context);
        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern bool BitBlt(IntPtr destination, int x, int y, int width, int height,
            IntPtr source, int sourceX, int sourceY, uint rasterOperation);
    }

    internal sealed class PinnedScreenshot : Form
    {
        private readonly Bitmap image;

        public PinnedScreenshot(Bitmap image, Point position)
        {
            this.image = image;
            Rectangle area = Screen.FromPoint(position).WorkingArea;
            Text = "Focus Time 置顶截图";
            FormBorderStyle = FormBorderStyle.SizableToolWindow;
            StartPosition = FormStartPosition.Manual;
            ShowInTaskbar = false;
            TopMost = true;
            var scale = Math.Min(1.0, Math.Min((area.Width - 32.0) / image.Width, (area.Height - 64.0) / image.Height));
            ClientSize = new Size(Math.Max(1, (int)(image.Width * scale)), Math.Max(1, (int)(image.Height * scale)));
            Location = new Point(Math.Max(area.Left, Math.Min(position.X, area.Right - Width)),
                Math.Max(area.Top, Math.Min(position.Y, area.Bottom - Height)));
            Controls.Add(new PictureBox { Dock = DockStyle.Fill, Image = image, SizeMode = PictureBoxSizeMode.Zoom });
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if (keyData != Keys.Escape)
                return base.ProcessCmdKey(ref message, keyData);
            Close();
            return true;
        }

        protected override void Dispose(bool disposing)
        {
            base.Dispose(disposing);
            if (disposing)
                image.Dispose();
        }
    }
}
