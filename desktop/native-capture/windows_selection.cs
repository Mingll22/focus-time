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
    internal sealed class SelectionOverlay : Form, IMessageFilter
    {
        private const int FramePadding = 10;
        private const int HandleSize = 9;
        private const int TextFramePadding = 6;
        private const int MaxNoteCharacters = 20000;
        private const float MinimumTextSize = 6f;
        private const TextFormatFlags TextLayout = TextFormatFlags.NoPadding | TextFormatFlags.NoPrefix |
            TextFormatFlags.TextBoxControl |
            TextFormatFlags.PreserveGraphicsClipping | TextFormatFlags.PreserveGraphicsTranslateTransform;
        private const int Gap = 8;
        private const float DefaultInkWidth = 3.5f;
        private const double LineSnapRatio = 0.099;
        private static readonly Color Accent = Color.FromArgb(156, 218, 184);
        private static readonly Color PanelColor = Color.FromArgb(241, 247, 244);
        private static readonly Color PanelInk = Color.FromArgb(25, 58, 44);
        private static readonly Color DefaultInk = Color.FromArgb(235, 78, 69);
        private readonly KeyValuePair<string, Color>[] inkColors =
        {
            new KeyValuePair<string, Color>(CaptureLanguage.Text("红色", "Red"), DefaultInk),
            new KeyValuePair<string, Color>(CaptureLanguage.Text("黄色", "Yellow"), Color.FromArgb(230, 165, 42)),
            new KeyValuePair<string, Color>(CaptureLanguage.Text("绿色", "Green"), Color.FromArgb(41, 154, 106)),
            new KeyValuePair<string, Color>(CaptureLanguage.Text("蓝色", "Blue"), Color.FromArgb(53, 123, 223)),
            new KeyValuePair<string, Color>(CaptureLanguage.Text("白色", "White"), Color.White),
            new KeyValuePair<string, Color>(CaptureLanguage.Text("黑色", "Black"), Color.FromArgb(36, 42, 39)),
        };

        private static readonly float[] InkWidths = { 2f, DefaultInkWidth, 6f };
        private static readonly float[] TextSizes = { 10f, 13f, 21f };
        private readonly string[] textSizesLabels = {
            CaptureLanguage.Text("小", "S"), CaptureLanguage.Text("中", "M"), CaptureLanguage.Text("大", "L"),
        };
        private readonly string[] textSizesDescriptions = {
            CaptureLanguage.Text("小字号", "Small text"), CaptureLanguage.Text("中字号", "Medium text"),
            CaptureLanguage.Text("大字号", "Large text"),
        };
        private const string AnnotationFont = "Microsoft YaHei UI";

        [Flags]
        private enum Grip { None = 0, Left = 1, Right = 2, Top = 4, Bottom = 8, Start = 16, End = 32 }
        private static readonly Grip[] CornerHandles =
        {
            Grip.Left | Grip.Top, Grip.Right | Grip.Top, Grip.Left | Grip.Bottom, Grip.Right | Grip.Bottom,
        };
        private static readonly Grip[] SideHandles = { Grip.Left, Grip.Top, Grip.Right, Grip.Bottom };
        private static readonly Grip[] BoxHandles =
        {
            Grip.Left | Grip.Top, Grip.Right | Grip.Top, Grip.Left | Grip.Bottom, Grip.Right | Grip.Bottom,
            Grip.Left, Grip.Top, Grip.Right, Grip.Bottom,
        };
        private static readonly Grip[] EndpointHandles = { Grip.Start, Grip.End };
        private enum Gesture { None, Select, Move, Resize, Annotate, EditShape }
        private enum Tool { Selection, Brush, Rectangle, Ellipse, Line, Arrow, Text }
        private enum ToolbarPanel { None, Annotation, Note }

        private readonly Rectangle desktop;
        private readonly List<Rectangle> windows;
        private readonly PreviewSurface clearSurface;
        private readonly SolidBrush shade = new SolidBrush(Color.FromArgb(138, 18, 30, 25));
        private readonly Font badgeFont = new Font("Segoe UI", 9);
        private readonly Pen framePen = new Pen(Accent, 2);
        private readonly SolidBrush handleBrush = new SolidBrush(PanelColor);
        private readonly Pen handleOutline = new Pen(PanelInk);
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
        private readonly CaptureToolbar.IconButton[] optionButtons = new CaptureToolbar.IconButton[InkWidths.Length];
        private readonly CaptureToolbar.IconButton undoButton;
        private readonly CaptureToolbar.IconButton removeButton;
        private readonly CaptureToolbar.IconButton noteButton;
        private readonly CapturePanel notePanel;
        private readonly TextBox noteInput;
        private readonly CaptureTagPicker tagPicker;
        private readonly Font noteFont = new Font("Microsoft YaHei UI", 10);
        private readonly Font noteLabelFont = new Font("Microsoft YaHei UI", 9, FontStyle.Bold);
        private readonly List<Annotation> annotations = new List<Annotation>();
        private readonly HashSet<Annotation> deletedAnnotations = new HashSet<Annotation>();
        private readonly Stack<Action> undoActions = new Stack<Action>();
        private Rectangle gestureOrigin;
        private Annotation activeShape;
        private Grip shapeHandle;
        private Point initialShapeStart, initialShapeEnd;
        private Rectangle initialShapeBounds;
        private Point start;
        private Gesture gesture;
        private Grip edges;
        private Tool tool;
        private Color inkColor = DefaultInk;
        private float inkWidth = DefaultInkWidth;
        private bool moved;
        private bool selected;
        private ToolbarPanel openPanel;
        private Annotation stroke;
        private AnnotationTextBox textInput;
        private Annotation originalText;
        private Font textFont;
        private Point textOrigin;
        private float textSize = TextSizes[1];
        private float editingTextSize;
        private bool textSizeChanged;

        public Rectangle Selection { get; private set; }
        public bool Pin { get; private set; }
        public string Note { get { return noteInput.Text; } }
        public string TagId { get { return tagPicker.TagId; } }

        public void SetTags(CaptureTag[] tags, string error)
        {
            tagPicker.SetTags(tags, error);
        }

        public void CompleteTagCreation(CaptureTag tag, string error)
        {
            tagPicker.CompleteCreation(tag, error);
        }

        public SelectionOverlay(Rectangle desktop, PreviewSurface snapshot, List<Rectangle> windows, Action<string> createTag = null)
        {
            this.desktop = desktop;
            this.windows = windows;
            Selection = PreviewAt(Cursor.Position);
            clearSurface = snapshot;

            Text = CaptureLanguage.Text("Focus Time 截图", "Focus Time Screenshot");
            AccessibleName = CaptureLanguage.Text("截图选区", "Screenshot selection");
            StartPosition = FormStartPosition.Manual;
            FormBorderStyle = FormBorderStyle.None;
            AutoScaleMode = AutoScaleMode.None;
            ShowInTaskbar = false;
            TopMost = true;
            Cursor = Cursors.Default;
            Bounds = desktop;
            SetStyle(ControlStyles.Opaque | ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.StandardClick | ControlStyles.StandardDoubleClick, true);

            using (var arrowhead = new AdjustableArrowCap(4, 5))
                arrowPen.CustomEndCap = arrowhead;

            toolbar = new CaptureToolbar(CaptureLanguage.Text("截图工具栏", "Screenshot toolbar"), 44);
            AddTool(Tool.Selection, CaptureIcon.Select, CaptureLanguage.Text("选择图形", "Select shapes"));
            toolButtons[Tool.Selection].SetActive(true);
            toolbar.AddSeparator();
            AddTool(Tool.Brush, CaptureIcon.Brush, CaptureLanguage.Text("画笔", "Brush"));
            AddTool(Tool.Rectangle, CaptureIcon.Rectangle, CaptureLanguage.Text("矩形", "Rectangle"));
            AddTool(Tool.Ellipse, CaptureIcon.Ellipse, CaptureLanguage.Text("椭圆", "Ellipse"));
            AddTool(Tool.Line, CaptureIcon.Line, CaptureLanguage.Text("直线", "Line"));
            AddTool(Tool.Arrow, CaptureIcon.Arrow, CaptureLanguage.Text("箭头", "Arrow"));
            AddTool(Tool.Text, CaptureIcon.Text, CaptureLanguage.Text("文字", "Text"));
            toolbar.AddSeparator();
            undoButton = toolbar.AddButton(CaptureIcon.Undo, CaptureLanguage.Text("撤销", "Undo"), Undo);
            undoButton.Enabled = false;
            removeButton = toolbar.AddButton(CaptureIcon.Remove, CaptureLanguage.Text("删除当前标注（Delete）", "Delete annotation (Delete)"), RemoveSelectedAnnotation);
            removeButton.Enabled = false;
            noteButton = toolbar.AddButton(CaptureIcon.Note, CaptureLanguage.Text("截图备注和标签", "Screenshot note and tags"), ToggleNote);
            toolbar.AddButton(CaptureIcon.Pin, CaptureLanguage.Text("置顶截图", "Pin screenshot"), () => CompleteCapture(pin: true));
            toolbar.AddSeparator();
            toolbar.AddButton(CaptureIcon.Cancel, CaptureLanguage.Text("取消（Esc）", "Cancel (Esc)"), CancelCapture);
            toolbar.AddButton(CaptureIcon.Confirm, CaptureLanguage.Text("完成（Enter）", "Done (Enter)"), () => CompleteCapture(pin: false));
            Controls.Add(toolbar);

            annotationPanel = new CaptureToolbar(CaptureLanguage.Text("标注颜色和笔画粗细", "Annotation color and thickness"), 34);
            foreach (var entry in inkColors)
            {
                Color color = entry.Value;
                swatches.Add(color, annotationPanel.AddButton(CaptureIcon.Swatch, entry.Key,
                    () => SelectColor(color), width: 30, swatch: color));
            }
            swatches[inkColor].SetActive(true);
            annotationPanel.AddSeparator();
            for (int i = 0; i < InkWidths.Length; i++)
            {
                int option = i;
                optionButtons[i] = annotationPanel.AddButton(CaptureIcon.StrokeWidth, "",
                    () => SelectOption(option), width: 32, strokeWidth: InkWidths[i]);
            }
            RefreshAnnotationOptions();
            Controls.Add(annotationPanel);

            notePanel = new CapturePanel
            {
                AccessibleName = CaptureLanguage.Text("截图备注", "Screenshot note"), Size = new Size(toolbar.Width, 152), Visible = false,
            };
            var noteLabel = new Label
            {
                Text = CaptureLanguage.Text("截图备注", "Screenshot note"), Font = noteLabelFont, AutoSize = true, Location = new Point(12, 9),
            };
            noteInput = new TextBox
            {
                Location = new Point(12, 32), Size = new Size(notePanel.Width - 24, 71),
                Font = noteFont, BackColor = notePanel.BackColor, ForeColor = CapturePanel.Ink,
                Multiline = true, AcceptsReturn = true, ScrollBars = ScrollBars.Vertical,
                BorderStyle = BorderStyle.None, MaxLength = int.MaxValue, AccessibleName = CaptureLanguage.Text("截图备注", "Screenshot note"),
            };
            var tagLabel = new Label
            {
                Text = CaptureLanguage.Text("标签", "Tags"), Font = noteLabelFont, AutoSize = true, Location = new Point(12, 118),
            };
            tagPicker = new CaptureTagPicker(this, noteFont, new Rectangle(62, 110, notePanel.Width - 74, 30),
                createTag, () => CompleteCapture(pin: false));
            SetTags(null, CaptureLanguage.Text("正在读取标签…", "Loading tags…"));
            notePanel.Controls.Add(noteLabel);
            notePanel.Controls.Add(tagLabel);
            notePanel.Controls.Add(tagPicker);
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
            Application.AddMessageFilter(this);
            Activate();
        }

        protected override void OnActivated(EventArgs args)
        {
            base.OnActivated(args);
            if (ClientRectangle.Contains(PointToClient(Cursor.Position)))
                Cursor.Current = Cursors.Default;
        }

        protected override void OnFormClosed(FormClosedEventArgs args)
        {
            Application.RemoveMessageFilter(this);
            base.OnFormClosed(args);
        }

        bool IMessageFilter.PreFilterMessage(ref Message message)
        {
            const int RightButtonDown = 0x0204;
            const int KeyDown = 0x0100;
            // The modal overlay owns this thread while the filter is installed, including native popups.
            if (message.Msg == RightButtonDown)
            {
                CancelCapture();
                return true;
            }
            if (message.Msg == KeyDown && message.WParam.ToInt32() == (int)Keys.Tab &&
                (ModifierKeys == Keys.None || ModifierKeys == Keys.Shift) &&
                ContainsFocus && gesture == Gesture.None && textInput == null)
            {
                // Handle Tab before the dialog can advance focus to a toolbar button.
                if (!selected)
                {
                    selected = true;
                    InvalidateFrame(Selection);
                }
                if (openPanel != ToolbarPanel.Note)
                    SetToolbarPanel(ToolbarPanel.Note);
                tagPicker.CycleTag(ModifierKeys == Keys.Shift);
                return true;
            }
            return false;
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            PaintBackdrop(args.Graphics, args.ClipRectangle, Point.Empty);
        }

        private void PaintBackdrop(Graphics graphics, Rectangle clip, Point origin, bool showTextFrame = true)
        {
            clip.Offset(origin);
            clip.Intersect(ClientRectangle);
            Rectangle clear = Rectangle.Intersect(clip, Selection);
            // Paint the mask only in the invalidated area of the window.
            IntPtr target = graphics.GetHdc();
            try
            {
                clearSurface.Copy(target, clip, origin);
            }
            finally
            {
                graphics.ReleaseHdc(target);
            }

            GraphicsState geometry = graphics.Save();
            graphics.TranslateTransform(-origin.X, -origin.Y);
            if (clear != clip)
                using (var outside = new Region(clip))
                {
                    outside.Exclude(clear);
                    graphics.FillRegion(shade, outside);
                }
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
            if (selected || moved)
            {
                Rectangle badge = Badge(Selection);
                graphics.FillRectangle(badgeBrush, badge);
                TextRenderer.DrawText(graphics, Selection.Width + " × " + Selection.Height, badgeFont, badge,
                    Color.White, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter |
                    TextFormatFlags.PreserveGraphicsTranslateTransform);
            }
            if (selected && !moved)
            {
                foreach (Point anchor in HandleAnchors(Selection))
                {
                    Rectangle handle = HandleRectangle(Selection, anchor);
                    graphics.FillRectangle(handleBrush, handle);
                    if (handle.Width > 1 && handle.Height > 1)
                        graphics.DrawRectangle(handleOutline, handle.X, handle.Y, handle.Width - 1, handle.Height - 1);
                }
            }
            if (showTextFrame && textInput != null && clear.Width > 0 && clear.Height > 0)
            {
                graphics.SetClip(clear, CombineMode.Intersect);
                Rectangle border = EditorFrame(textInput.Bounds);
                graphics.DrawRectangle(handleOutline, border.X, border.Y, border.Width - 1, border.Height - 1);
            }
            if (activeShape != null && clear.Width > 0 && clear.Height > 0)
            {
                graphics.SetClip(clear, CombineMode.Intersect);
                if (activeShape.IsText || activeShape.IsBrush)
                {
                    Rectangle border = activeShape.IsText ? activeShape.TextFrame : activeShape.Bounds;
                    graphics.DrawRectangle(handleOutline, border.X, border.Y, border.Width - 1, border.Height - 1);
                }
                foreach (Grip handle in activeShape.Handles)
                {
                    Point anchor = activeShape.Anchor(handle);
                    if (!Selection.Contains(anchor))
                        continue;
                    Rectangle box = HandleRectangle(Selection, anchor);
                    graphics.FillRectangle(handleBrush, box);
                    graphics.DrawRectangle(handleOutline, box.X, box.Y, box.Width - 1, box.Height - 1);
                }
            }
            graphics.Restore(geometry);
        }

        private void PaintAnnotations(Graphics graphics)
        {
            graphics.SmoothingMode = SmoothingMode.AntiAlias;
            foreach (Annotation annotation in annotations)
                if (annotation != originalText)
                    annotation.Paint(graphics, inkPen, arrowPen);
            if (stroke != null)
                stroke.Paint(graphics, inkPen, arrowPen);
        }

        public Bitmap RenderBaseImage()
        {
            var image = new Bitmap(Selection.Width, Selection.Height, PixelFormat.Format24bppRgb);
            try
            {
                clearSurface.CopyTo(image, Selection);
                return image;
            }
            catch
            {
                image.Dispose();
                throw;
            }
        }

        public object[] ExportAnnotations()
        {
            var marks = new List<object>();
            foreach (Annotation annotation in annotations)
                if (annotation.Bounds.IntersectsWith(Selection))
                    marks.Add(annotation.Export(Selection.Location));
            return marks.ToArray();
        }

        public Bitmap RenderSelection()
        {
            Bitmap image = RenderBaseImage();
            if (annotations.Count == 0 && stroke == null)
                return image;

            try
            {
                // Paint onto the screenshot pixels so GDI antialiasing blends with the same backdrop as the editor.
                using (var surface = new PreviewSurface(image))
                {
                    using (Graphics graphics = surface.CreateGraphics())
                    {
                        graphics.TranslateTransform(-Selection.X, -Selection.Y);
                        PaintAnnotations(graphics);
                    }
                    surface.CopyTo(image);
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
            FinishText();
            ActiveControl = null;
            start = args.Location;
            if (!selected)
                SetSelection(PreviewAt(PointToScreen(start)));
            gestureOrigin = Selection;
            edges = selected ? HitEdges(start) : Grip.None;
            moved = false;

            shapeHandle = HitShapeHandle(start);
            Annotation shape = shapeHandle == Grip.None ? null : activeShape;
            if (shape == null && selected && edges == Grip.None && Selection.Contains(start))
                shape = FindShape(start);

            if (args.Clicks == 2 && shape != null && shape.IsText)
            {
                SetTool(Tool.Text);
                SetToolbarPanel(ToolbarPanel.Annotation);
                StartText(shape.TextLocation, shape);
                return;
            }

            SelectShape(shape);
            if (shape != null)
            {
                initialShapeStart = shape.Origin;
                initialShapeEnd = shape.Endpoint;
                initialShapeBounds = shape.GeometryBounds;
                gesture = Gesture.EditShape;
            }
            else if (edges != Grip.None)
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
            {
                if (!selected)
                    SetSelection(PreviewAt(PointToScreen(args.Location)));
            }
            else
                MovePointer(args.Location);
        }

        private void MovePointer(Point location)
        {
            if (gesture == Gesture.EditShape)
            {
                MoveShape(location);
                return;
            }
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
                {
                    AddAnnotation(stroke);
                    if (stroke.IsShape)
                        SelectShape(stroke);
                }
                else
                    stroke.Dispose();
                stroke = null;
            }
            if (gesture == Gesture.EditShape &&
                (activeShape.Origin != initialShapeStart || activeShape.Endpoint != initialShapeEnd))
            {
                Annotation shape = activeShape;
                Point beforeStart = initialShapeStart, beforeEnd = initialShapeEnd;
                undoActions.Push(() =>
                {
                    SetShapePoints(shape, beforeStart, beforeEnd);
                    SelectShape(shape);
                });
            }
            gesture = Gesture.None;
            moved = false;
            selected = true;
            Capture = false;
            InvalidateFrame(Selection);
            ShowToolbar();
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
            if (gesture == Gesture.EditShape)
                SetShapePoints(activeShape, initialShapeStart, initialShapeEnd);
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
                (edges & Grip.Left) != 0 ? Bound(original.Left + dx, 0, original.Right - minWidth) : original.Left,
                (edges & Grip.Top) != 0 ? Bound(original.Top + dy, 0, original.Bottom - minHeight) : original.Top,
                (edges & Grip.Right) != 0 ? Bound(original.Right + dx, original.Left + minWidth, ClientSize.Width) : original.Right,
                (edges & Grip.Bottom) != 0 ? Bound(original.Bottom + dy, original.Top + minHeight, ClientSize.Height) : original.Bottom);
        }

        private Grip HitEdges(Point point)
        {
            if (!Rectangle.Inflate(Selection, FramePadding, FramePadding).Contains(point))
                return Grip.None;
            int left = Math.Abs(point.X - Selection.Left);
            int right = Math.Abs(point.X - (Selection.Right - 1));
            int top = Math.Abs(point.Y - Selection.Top);
            int bottom = Math.Abs(point.Y - (Selection.Bottom - 1));
            Grip horizontal = Math.Min(left, right) > FramePadding ? Grip.None : left <= right ? Grip.Left : Grip.Right;
            Grip vertical = Math.Min(top, bottom) > FramePadding ? Grip.None : top <= bottom ? Grip.Top : Grip.Bottom;
            return horizontal | vertical;
        }

        private Annotation FindShape(Point point)
        {
            for (int i = annotations.Count - 1; i >= 0; i--)
                if ((!annotations[i].IsBrush || tool == Tool.Selection) && annotations[i].Hit(point, false))
                    return annotations[i];
            if (activeShape != null && activeShape.Hit(point, true))
                return activeShape;
            if (tool == Tool.Selection)
            {
                for (int i = annotations.Count - 1; i >= 0; i--)
                    if (annotations[i].Hit(point, true))
                        return annotations[i];
            }
            return null;
        }

        private void SelectShape(Annotation shape)
        {
            if (activeShape == shape)
                return;
            if (activeShape != null)
                Invalidate(activeShape.Bounds);
            activeShape = shape;
            removeButton.Enabled = shape != null;
            if (shape != null)
                Invalidate(shape.Bounds);
        }

        private Grip HitShapeHandle(Point point)
        {
            if (activeShape == null || !Selection.Contains(point))
                return Grip.None;
            Grip nearest = Grip.None;
            int bestDistance = HandleSize * HandleSize;
            foreach (Grip handle in activeShape.Handles)
            {
                Point anchor = activeShape.Anchor(handle);
                if (!Selection.Contains(anchor))
                    continue;
                int dx = point.X - anchor.X, dy = point.Y - anchor.Y;
                int distance = dx * dx + dy * dy;
                if (distance < bestDistance)
                {
                    bestDistance = distance;
                    nearest = handle;
                }
            }
            return nearest;
        }

        private void MoveShape(Point location)
        {
            int dx = location.X - start.X, dy = location.Y - start.Y;
            Point a = initialShapeStart, b = initialShapeEnd;
            if (dx == 0 && dy == 0)
            {
                SetShapePoints(activeShape, a, b);
                return;
            }

            if (shapeHandle == Grip.None)
            {
                dx = Bound(dx, Math.Min(0, Selection.Left - initialShapeBounds.Left),
                    Math.Max(0, Selection.Right - initialShapeBounds.Right));
                dy = Bound(dy, Math.Min(0, Selection.Top - initialShapeBounds.Top),
                    Math.Max(0, Selection.Bottom - initialShapeBounds.Bottom));
                a.Offset(dx, dy);
                b.Offset(dx, dy);
            }
            else if (activeShape.IsText)
            {
                ResizeText(ref a, ref b, dx, dy);
            }
            else if (shapeHandle == Grip.Start)
            {
                a.Offset(dx, dy);
                a = activeShape.Snap(b, Clamp(a, Selection));
            }
            else if (shapeHandle == Grip.End)
            {
                b.Offset(dx, dy);
                b = activeShape.Snap(a, Clamp(b, Selection));
            }
            else
            {
                Point min = new Point(Math.Min(a.X, b.X), Math.Min(a.Y, b.Y));
                Point max = new Point(Math.Max(a.X, b.X), Math.Max(a.Y, b.Y));
                if ((shapeHandle & Grip.Left) != 0)
                    min.X = Bound(min.X + dx, Selection.Left, max.X - 1);
                if ((shapeHandle & Grip.Right) != 0)
                    max.X = Bound(max.X + dx, min.X + 1, Selection.Right - 1);
                if ((shapeHandle & Grip.Top) != 0)
                    min.Y = Bound(min.Y + dy, Selection.Top, max.Y - 1);
                if ((shapeHandle & Grip.Bottom) != 0)
                    max.Y = Bound(max.Y + dy, min.Y + 1, Selection.Bottom - 1);
                a = min;
                b = max;
            }
            if (a != b || activeShape.IsBrush)
                SetShapePoints(activeShape, a, b);
        }

        private void ResizeText(ref Point a, ref Point b, int dx, int dy)
        {
            int width = b.X - a.X, height = b.Y - a.Y;
            if (width == 0 || height == 0)
                return;

            bool fromLeft = (shapeHandle & Grip.Left) != 0;
            bool fromTop = (shapeHandle & Grip.Top) != 0;
            Point anchor = new Point(fromLeft ? b.X : a.X, fromTop ? b.Y : a.Y);
            int horizontalRoom = fromLeft ? anchor.X - Selection.Left : Selection.Right - 1 - anchor.X;
            int verticalRoom = fromTop ? anchor.Y - Selection.Top : Selection.Bottom - 1 - anchor.Y;
            double maximum = Math.Min(horizontalRoom / (double)width, verticalRoom / (double)height);
            if (maximum <= 0)
                return;

            double horizontal = width + (fromLeft ? -dx : dx);
            double vertical = height + (fromTop ? -dy : dy);
            // Project the pointer onto the original diagonal to scale both axes together.
            double scale = (horizontal * width + vertical * height) / ((double)width * width + (double)height * height);
            double minimum = MinimumTextSize / activeShape.EffectiveTextSize;
            scale = Math.Min(maximum, Math.Max(Math.Min(1, minimum), scale));
            int newWidth = Math.Max(1, (int)Math.Round(width * scale));
            int newHeight = Math.Max(1, (int)Math.Round(height * scale));
            a = new Point(fromLeft ? anchor.X - newWidth : anchor.X, fromTop ? anchor.Y - newHeight : anchor.Y);
            b = new Point(fromLeft ? anchor.X : anchor.X + newWidth, fromTop ? anchor.Y : anchor.Y + newHeight);
        }

        private void SetShapePoints(Annotation shape, Point a, Point b)
        {
            if (shape.Origin == a && shape.Endpoint == b)
                return;
            Rectangle previous = shape.Bounds;
            shape.SetPoints(a, b);
            Invalidate(Rectangle.Union(previous, shape.Bounds));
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
            tagPicker.Close();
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
            undoButton.Enabled = undoActions.Count != 0;
        }

        private Rectangle PreviewAt(Point screenPoint)
        {
            foreach (Rectangle bounds in windows)
                if (bounds.Contains(screenPoint))
                {
                    Rectangle area = Rectangle.Intersect(bounds, desktop);
                    area.Offset(-desktop.Left, -desktop.Top);
                    return area;
                }
            return MonitorArea(screenPoint);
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
            FinishText();
            SetTool(tool == next && openPanel == ToolbarPanel.Annotation ? Tool.Selection : next);
            if (tool != Tool.Selection)
                SelectShape(null);
            SetToolbarPanel(tool == Tool.Selection ? ToolbarPanel.None : ToolbarPanel.Annotation);
        }

        private void SetTool(Tool next)
        {
            toolButtons[tool].SetActive(false);
            tool = next;
            toolButtons[tool].SetActive(true);
            RefreshAnnotationOptions();
        }

        private void SelectColor(Color color)
        {
            swatches[inkColor].SetActive(false);
            inkColor = color;
            swatches[inkColor].SetActive(true);
            if (textInput != null)
            {
                textInput.ForeColor = color;
                textInput.Focus();
            }
        }

        private void RefreshAnnotationOptions()
        {
            bool text = tool == Tool.Text;
            annotationPanel.AccessibleName = text ? CaptureLanguage.Text("文字颜色和字号", "Text color and size") : CaptureLanguage.Text("标注颜色和笔画粗细", "Annotation color and thickness");
            for (int i = 0; i < optionButtons.Length; i++)
            {
                string label = text ? textSizesDescriptions[i] : string.Format(
                    System.Globalization.CultureInfo.InvariantCulture,
                    CaptureLanguage.Text("笔画粗细 {0:0.#} 像素", "Stroke width {0:0.#} px"), InkWidths[i]);
                annotationPanel.SetOption(optionButtons[i], label, text ? textSizesLabels[i] : null);
                optionButtons[i].SetActive(text ? TextSizes[i] == textSize : InkWidths[i] == inkWidth);
            }
        }

        private void SelectOption(int index)
        {
            if (tool == Tool.Text)
            {
                textSize = TextSizes[index];
                if (textInput != null)
                {
                    textSizeChanged = true;
                    editingTextSize = textSize;
                    LayoutTextInput();
                    textInput.Focus();
                }
            }
            else
                inkWidth = InkWidths[index];
            RefreshAnnotationOptions();
        }

        private void ToggleNote()
        {
            FinishText();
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

        private Rectangle EditorFrame(Rectangle content)
        {
            return Rectangle.Intersect(Selection, Rectangle.Inflate(content, TextFramePadding, TextFramePadding));
        }

        private void StartText(Point point, Annotation original = null)
        {
            originalText = original;
            textOrigin = point;
            editingTextSize = original == null ? textSize : original.EffectiveTextSize;
            textSizeChanged = false;
            SelectShape(null);
            textInput = new AnnotationTextBox
            {
                MaxLength = 1024, ForeColor = original == null ? inkColor : original.Ink,
                Multiline = true, WordWrap = true, AcceptsReturn = true,
                BorderStyle = BorderStyle.None, AccessibleName = CaptureLanguage.Text("截图文字", "Screenshot text"),
                Text = original == null ? "" : original.Value,
            };
            Controls.Add(textInput);
            LayoutTextInput();
            textInput.TextChanged += (sender, args) => LayoutTextInput();
            textInput.BringToFront();
            textInput.SelectionStart = textInput.TextLength;
            textInput.Focus();
        }

        private static Size MeasureTextLine(Graphics graphics, string line, Font font)
        {
            return TextRenderer.MeasureText(graphics, line, font, Size.Empty, TextLayout | TextFormatFlags.SingleLine);
        }

        private Size MeasureTextInput(Font font, Graphics graphics, int lineHeight)
        {
            int width = lineHeight;
            foreach (string line in textInput.Text.Split('\n'))
                width = Math.Max(width, MeasureTextLine(graphics, line.TrimEnd('\r'), font).Width);
            width = Math.Min(Selection.Width, width + 12);
            textInput.Width = width;
            return new Size(width, lineHeight * textInput.DisplayLineCount + 2);
        }

        private void LayoutTextInput()
        {
            Rectangle before = textInput.Bounds;
            if (textFont == null || textFont.Size != editingTextSize)
                SetEditorFont(editingTextSize);
            int y;
            Size size;
            using (Graphics graphics = CreateGraphics())
            {
                // Use the font metrics from TextRenderer so the saved image includes the last line.
                int lineHeight = MeasureTextLine(graphics, "M", textFont).Height;
                int oneLineHeight = Math.Min(Selection.Height, lineHeight + 2);
                y = Bound(textOrigin.Y, Selection.Top, Selection.Bottom - oneLineHeight);
                int availableHeight = Selection.Bottom - y;
                size = MeasureTextInput(textFont, graphics, lineHeight);
                while (size.Height > availableHeight && textFont.Size > 1f)
                {
                    float fit = textFont.Size * Math.Max(1, availableHeight - 2) / (size.Height - 2);
                    SetEditorFont(Math.Max(1f, Math.Min(textFont.Size - 1f, fit)));
                    lineHeight = MeasureTextLine(graphics, "M", textFont).Height;
                    size = MeasureTextInput(textFont, graphics, lineHeight);
                }
                size.Height = Math.Min(availableHeight, size.Height);
            }
            int x = Bound(textOrigin.X, Selection.Left, Selection.Right - size.Width);
            var bounds = new Rectangle(new Point(x, y), size);
            if (bounds != before || !textInput.HasBackdrop)
            {
                using (var backdrop = new Bitmap(bounds.Width, bounds.Height, PixelFormat.Format24bppRgb))
                using (var surface = new PreviewSurface(backdrop))
                {
                    using (Graphics graphics = surface.CreateGraphics())
                        PaintBackdrop(graphics, new Rectangle(Point.Empty, bounds.Size), bounds.Location, showTextFrame: false);
                    textInput.SetBackdrop(surface);
                }
                textInput.Bounds = bounds;
                Invalidate(Rectangle.Union(EditorFrame(before), EditorFrame(bounds)));
            }
            if (textInput.Focused)
                textInput.ScrollToCaret();
            // The transparent Win32 edit control can leave old glyphs after an in-place edit.
            // Repaint the whole control from its backdrop even when its bounds did not change.
            textInput.Invalidate(true);
        }

        private void SetEditorFont(float size)
        {
            Font previous = textFont;
            textFont = new Font(AnnotationFont, size);
            textInput.Font = textFont;
            if (previous != null)
                previous.Dispose();
        }

        private void FinishText(bool accept = true)
        {
            if (textInput == null)
                return;
            AnnotationTextBox input = textInput;
            Annotation original = originalText;
            Rectangle frame = EditorFrame(input.Bounds);
            textInput = null;
            originalText = null;
            Controls.Remove(input);
            if (original != null)
                SelectShape(original);
            using (input)
            using (textFont)
            {
                string value = input.Text;
                if (accept && (original == null || value != original.Value ||
                    input.ForeColor != original.Ink || textSizeChanged))
                {
                    Annotation annotation = string.IsNullOrWhiteSpace(value) ? null :
                        new Annotation(value, input.DisplayText(), input.ForeColor, textFont.Size, frame, input.Location, input.Size);
                    if (original == null && annotation != null)
                    {
                        AddAnnotation(annotation);
                        SelectShape(annotation);
                    }
                    else if (original != null)
                    {
                        int index = annotations.IndexOf(original);
                        annotations.RemoveAt(index);
                        if (annotation != null)
                            annotations.Insert(index, annotation);
                        undoActions.Push(() =>
                        {
                            if (annotation != null)
                                annotations.RemoveAt(index);
                            annotations.Insert(index, original);
                            SelectShape(original);
                        });
                        SelectShape(annotation);
                    }
                }
            }
            textFont = null;
            Invalidate(frame);
            undoButton.Enabled = undoActions.Count != 0;
        }

        private void AddAnnotation(Annotation annotation)
        {
            annotations.Add(annotation);
            undoActions.Push(() =>
            {
                if (activeShape == annotation)
                    SelectShape(null);
                annotations.RemoveAt(annotations.Count - 1);
                Invalidate(annotation.Bounds);
                annotation.Dispose();
            });
        }

        private void RemoveSelectedAnnotation()
        {
            Annotation removed = activeShape;
            if (gesture != Gesture.None || removed == null)
                return;

            int index = annotations.IndexOf(removed);
            annotations.RemoveAt(index);
            deletedAnnotations.Add(removed);
            SelectShape(null);
            undoActions.Push(() =>
            {
                deletedAnnotations.Remove(removed);
                annotations.Insert(index, removed);
                SelectShape(removed);
            });
            undoButton.Enabled = true;
        }

        private void Undo()
        {
            if (gesture != Gesture.None)
                return;
            FinishText();
            if (undoActions.Count == 0)
                return;
            undoActions.Pop()();
            undoButton.Enabled = undoActions.Count != 0;
        }

        protected override void WndProc(ref Message message)
        {
            const int EditControlColor = 0x0133; // WM_CTLCOLOREDIT
            if (message.Msg == EditControlColor && textInput != null && textInput.IsHandleCreated &&
                textInput.HasBackdrop && message.LParam == textInput.Handle)
            {
                message.Result = textInput.PaintNativeBackground(message.WParam);
                return;
            }
            base.WndProc(ref message);
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if (keyData == Keys.Enter && !noteInput.Focused && !tagPicker.HasFocus && (textInput == null || !textInput.Focused))
            {
                CompleteCapture(pin: false);
                return true;
            }
            if (keyData == Keys.Escape)
            {
                if (tagPicker.Close())
                    return true;
                if (textInput != null)
                    FinishText(accept: false);
                else
                    CancelCapture();
                return true;
            }
            if (keyData == Keys.Delete && textInput == null && !noteInput.Focused && !tagPicker.HasFocus && activeShape != null)
            {
                RemoveSelectedAnnotation();
                return true;
            }
            if (keyData == (Keys.Control | Keys.Z) && textInput == null && !noteInput.Focused && !tagPicker.HasFocus)
            {
                Undo();
                return true;
            }
            return base.ProcessCmdKey(ref message, keyData);
        }

        private void CancelCapture()
        {
            DialogResult = DialogResult.Cancel;
        }

        private void CompleteCapture(bool pin)
        {
            if (!selected || gesture != Gesture.None || tagPicker.IsCreating)
                return;
            if (!pin && NoteExceedsLimit())
            {
                MessageBox.Show(this,
                    CaptureLanguage.Text("截图备注最多可保存 20,000 个字符。", "Screenshot notes can contain up to 20,000 characters."),
                    Text, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                SetToolbarPanel(ToolbarPanel.Note);
                noteInput.Focus();
                return;
            }
            FinishText();
            Pin = pin;
            DialogResult = DialogResult.OK;
        }

        private bool NoteExceedsLimit()
        {
            string value = Note;
            if (value.Length <= MaxNoteCharacters)
                return false;
            int characters = value.Length;
            for (int i = 0; i + 1 < value.Length; i++)
                if (char.IsSurrogatePair(value, i))
                {
                    characters--;
                    i++;
                }
            return characters > MaxNoteCharacters;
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
                foreach (Annotation annotation in deletedAnnotations)
                    annotation.Dispose();
                shade.Dispose();
                badgeFont.Dispose();
                if (textFont != null)
                    textFont.Dispose();
                Application.RemoveMessageFilter(this);
                framePen.Dispose();
                handleBrush.Dispose();
                handleOutline.Dispose();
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
            private const int TransparentBackground = 1;
            private const int EditAutoVerticalScroll = 0x0040;
            private const int EditGetLineCount = 0x00BA;
            private IntPtr backdropBrush;

            protected override CreateParams CreateParams
            {
                get
                {
                    CreateParams parameters = base.CreateParams;
                    // Accept the next line before the TextChanged handler grows the editor.
                    parameters.Style |= EditAutoVerticalScroll;
                    return parameters;
                }
            }

            public int DisplayLineCount
            {
                get { return SendMessage(Handle, EditGetLineCount, IntPtr.Zero, IntPtr.Zero).ToInt32(); }
            }
            public bool HasBackdrop { get { return backdropBrush != IntPtr.Zero; } }

            public string DisplayText()
            {
                string value = Text;
                var lines = new List<string>();
                int start = 0;
                for (int i = 1, count = DisplayLineCount; i < count; i++)
                {
                    int next = GetFirstCharIndexFromLine(i);
                    if (next < start)
                        break;
                    lines.Add(value.Substring(start, next - start).TrimEnd('\r', '\n'));
                    start = next;
                }
                lines.Add(value.Substring(start));
                return string.Join("\r\n", lines);
            }

            public void SetBackdrop(PreviewSurface surface)
            {
                IntPtr previous = backdropBrush;
                backdropBrush = surface.CreateBrush();
                if (previous != IntPtr.Zero)
                    DeleteObject(previous);
            }

            public IntPtr PaintNativeBackground(IntPtr context)
            {
                // Anchor the snapshot to the edit control even when Windows supplies a translated paint DC.
                Point origin = Point.Empty;
                LPtoDP(context, ref origin, 1);
                SetBrushOrgEx(context, origin.X, origin.Y, IntPtr.Zero);
                SetBkMode(context, TransparentBackground);
                SetTextColor(context, ColorTranslator.ToWin32(ForeColor));
                return backdropBrush;
            }

            protected override void Dispose(bool disposing)
            {
                base.Dispose(disposing);
                if (disposing && backdropBrush != IntPtr.Zero)
                {
                    DeleteObject(backdropBrush);
                    backdropBrush = IntPtr.Zero;
                }
            }

            [DllImport("gdi32.dll")]
            private static extern bool DeleteObject(IntPtr value);
            [DllImport("gdi32.dll")]
            private static extern bool LPtoDP(IntPtr context, ref Point point, int count);
            [DllImport("gdi32.dll")]
            private static extern bool SetBrushOrgEx(IntPtr context, int x, int y, IntPtr previous);
            [DllImport("gdi32.dll")]
            private static extern int SetBkMode(IntPtr context, int mode);
            [DllImport("gdi32.dll")]
            private static extern uint SetTextColor(IntPtr context, int color);
            [DllImport("user32.dll", CharSet = CharSet.Unicode)]
            private static extern IntPtr SendMessage(IntPtr window, int message, IntPtr wParam, IntPtr lParam);
        }

        private sealed class Annotation : IDisposable
        {
            private readonly Tool tool;
            private readonly Color color;
            private readonly float width;
            private readonly GraphicsPath path;
            private Point origin;
            private readonly string text;
            private readonly string displayText;
            private readonly Size textLayout;
            private readonly Size textInset;
            private readonly int textOriginalWidth;
            private readonly float textSize;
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

            public Annotation(string text, string displayText, Color color, float textSize, Rectangle frame, Point location, Size layout)
            {
                tool = Tool.Text;
                this.text = text;
                this.displayText = displayText;
                this.color = color;
                this.textSize = textSize;
                origin = frame.Location;
                endpoint = new Point(frame.Right - 1, frame.Bottom - 1);
                textLayout = layout;
                textInset = new Size(location.X - frame.Left, location.Y - frame.Top);
                textOriginalWidth = Math.Max(1, endpoint.X - origin.X);
            }

            public Point Origin { get { return origin; } }
            public Point Endpoint { get { return endpoint; } }
            private bool IsBox { get { return tool == Tool.Rectangle || tool == Tool.Ellipse; } }
            public bool IsText { get { return tool == Tool.Text; } }
            public bool IsBrush { get { return tool == Tool.Brush; } }
            public bool IsShape { get { return IsBox || IsText || tool == Tool.Line || tool == Tool.Arrow; } }
            public Rectangle TextFrame
            {
                get { return Rectangle.FromLTRB(origin.X, origin.Y, endpoint.X + 1, endpoint.Y + 1); }
            }
            public Grip[] Handles
            {
                get
                {
                    if (IsText)
                        return CornerHandles;
                    if (IsBrush)
                        return Array.Empty<Grip>();
                    return tool == Tool.Rectangle ? BoxHandles : tool == Tool.Ellipse ? SideHandles : EndpointHandles;
                }
            }

            public bool HasContent
            {
                get { return tool == Tool.Brush || (IsBox ? origin.X != endpoint.X && origin.Y != endpoint.Y : origin != endpoint); }
            }

            public string Value { get { return text; } }
            public Color Ink { get { return color; } }
            public float EffectiveTextSize { get { return (float)(textSize * TextScale); } }
            private double TextScale { get { return TextScaleForWidth(endpoint.X - origin.X); } }

            public Point TextLocation
            {
                get
                {
                    return new Point(origin.X + (int)Math.Round(textInset.Width * TextScale),
                        origin.Y + (int)Math.Round(textInset.Height * TextScale));
                }
            }

            private double TextScaleForWidth(int width)
            {
                return Math.Max(1, width) / (double)textOriginalWidth;
            }

            public Point Anchor(Grip handle)
            {
                if (handle == Grip.Start)
                    return origin;
                if (handle == Grip.End)
                    return endpoint;
                int x = (handle & Grip.Left) != 0 ? Math.Min(origin.X, endpoint.X) :
                    (handle & Grip.Right) != 0 ? Math.Max(origin.X, endpoint.X) : (origin.X + endpoint.X) / 2;
                int y = (handle & Grip.Top) != 0 ? Math.Min(origin.Y, endpoint.Y) :
                    (handle & Grip.Bottom) != 0 ? Math.Max(origin.Y, endpoint.Y) : (origin.Y + endpoint.Y) / 2;
                return new Point(x, y);
            }

            public bool Hit(Point point, bool interior)
            {
                if (IsText)
                    return TextFrame.Contains(point);
                double tolerance = Math.Max(5, width / 2 + 2);
                if (IsBrush)
                    return HitBrush(point, tolerance);
                if (!IsBox)
                {
                    double dx = endpoint.X - origin.X, dy = endpoint.Y - origin.Y;
                    double x = point.X - origin.X, y = point.Y - origin.Y;
                    double t = Math.Max(0, Math.Min(1, (x * dx + y * dy) / (dx * dx + dy * dy)));
                    x -= dx * t;
                    y -= dy * t;
                    return x * x + y * y <= tolerance * tolerance;
                }
                double rx = Math.Abs(origin.X - endpoint.X) / 2.0, ry = Math.Abs(origin.Y - endpoint.Y) / 2.0;
                double offsetX = Math.Abs(point.X - (origin.X + endpoint.X) / 2.0);
                double offsetY = Math.Abs(point.Y - (origin.Y + endpoint.Y) / 2.0);
                if (tool == Tool.Rectangle)
                    return offsetX <= rx + tolerance && offsetY <= ry + tolerance &&
                        (interior || offsetX >= rx - tolerance || offsetY >= ry - tolerance);
                return InEllipse(offsetX, offsetY, rx + tolerance, ry + tolerance) &&
                    (interior || !InEllipse(offsetX, offsetY, rx - tolerance, ry - tolerance));
            }

            private bool HitBrush(Point point, double tolerance)
            {
                int padding = (int)Math.Ceiling(tolerance);
                if (!Rectangle.Inflate(GeometryBounds, padding, padding).Contains(point))
                    return false;

                if (path.PointCount == 0)
                {
                    double dx = point.X - origin.X, dy = point.Y - origin.Y;
                    return dx * dx + dy * dy <= tolerance * tolerance;
                }
                using (var pen = new Pen(color, (float)(2 * tolerance))
                {
                    StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round,
                })
                    return path.IsOutlineVisible(point, pen);
            }

            private static bool InEllipse(double x, double y, double rx, double ry)
            {
                return rx > 0 && ry > 0 && x * x / (rx * rx) + y * y / (ry * ry) <= 1;
            }

            public void SetPoints(Point a, Point b)
            {
                if (path != null && path.PointCount != 0 && a != origin)
                    using (var translation = new Matrix())
                    {
                        translation.Translate(a.X - origin.X, a.Y - origin.Y);
                        path.Transform(translation);
                    }
                origin = a;
                endpoint = b;
            }

            private int StrokePadding
            {
                get
                {
                    int ink = (int)Math.Ceiling(width * (tool == Tool.Arrow ? 5 : 0.5f)) + 2;
                    return IsShape ? Math.Max(ink, HandleSize) : ink;
                }
            }

            public Rectangle GeometryBounds
            {
                get
                {
                    if (path == null || path.PointCount == 0)
                        return Between(origin, endpoint);
                    Rectangle bounds = Rectangle.Ceiling(path.GetBounds());
                    return new Rectangle(bounds.X, bounds.Y, bounds.Width + 1, bounds.Height + 1);
                }
            }

            public Rectangle Bounds
            {
                get
                {
                    return IsText ? Rectangle.Inflate(TextFrame, HandleSize, HandleSize) :
                        Rectangle.Inflate(GeometryBounds, StrokePadding, StrokePadding);
                }
            }

            public Point Snap(Point fixedPoint, Point point)
            {
                if (tool == Tool.Line)
                {
                    int dx = Math.Abs(point.X - fixedPoint.X);
                    int dy = Math.Abs(point.Y - fixedPoint.Y);
                    // Snap within about 5.7 degrees of either axis.
                    if (dy <= dx * LineSnapRatio)
                        point.Y = fixedPoint.Y;
                    else if (dx <= dy * LineSnapRatio)
                        point.X = fixedPoint.X;
                }
                return point;
            }

            public Rectangle MoveTo(Point point)
            {
                point = Snap(origin, point);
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

            private Rectangle TextArea
            {
                get
                {
                    return new Rectangle(TextLocation, new Size(
                        Math.Max(1, (int)Math.Round(textLayout.Width * TextScale)),
                        Math.Max(1, (int)Math.Round(textLayout.Height * TextScale))));
                }
            }

            public object Export(Point imageOrigin)
            {
                string kind = tool.ToString().ToLowerInvariant();
                string cssColor = string.Format("#{0:x2}{1:x2}{2:x2}", color.R, color.G, color.B);
                if (IsText)
                {
                    Rectangle area = TextArea;
                    return new
                    {
                        tool = kind, color = cssColor,
                        text = text.Replace("\r\n", "\n"),
                        lines = displayText.Replace("\r\n", "\n").Split('\n'),
                        points = new[] { ImagePoint(area.Location, imageOrigin),
                            ImagePoint(new Point(area.Right, area.Bottom), imageOrigin) },
                    };
                }
                object[] points;
                if (tool == Tool.Brush)
                    points = path.PointCount == 0 ? new[] { ImagePoint(origin, imageOrigin) } :
                        Array.ConvertAll(path.PathPoints, point => ImagePoint(point, imageOrigin));
                else
                    points = new[] { ImagePoint(origin, imageOrigin), ImagePoint(endpoint, imageOrigin) };

                return new { tool = kind, color = cssColor, weight = width, points = points };
            }

            private static object ImagePoint(PointF point, Point imageOrigin)
            {
                return new { x = point.X - imageOrigin.X, y = point.Y - imageOrigin.Y };
            }

            public void Paint(Graphics graphics, Pen pen, Pen arrow)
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
                    case Tool.Line:
                    case Tool.Arrow:
                        if (HasContent)
                            graphics.DrawLine(pen, origin, endpoint);
                        break;
                    case Tool.Text:
                        using (var font = new Font(AnnotationFont, EffectiveTextSize))
                            TextRenderer.DrawText(graphics, displayText, font, TextArea, color, TextLayout);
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

        public PreviewSurface(Bitmap image) : this(image.GetHbitmap())
        {
        }

        private PreviewSurface(IntPtr bitmap)
        {
            if (bitmap == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            this.bitmap = bitmap;
            try
            {
                context = CreateCompatibleDC(IntPtr.Zero);
                if (context == IntPtr.Zero)
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                previous = SelectObject(context, bitmap);
                if (previous == IntPtr.Zero || previous == new IntPtr(-1))
                    throw new Win32Exception(Marshal.GetLastWin32Error());
            }
            catch
            {
                DeleteObject(bitmap);
                if (context != IntPtr.Zero)
                    DeleteDC(context);
                throw;
            }
        }

        public static PreviewSurface CaptureDesktop(Rectangle desktop)
        {
            IntPtr screen = GetDC(IntPtr.Zero);
            if (screen == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            try
            {
                var surface = new PreviewSurface(CreateCompatibleBitmap(screen, desktop.Width, desktop.Height));
                try
                {
                    // SRCCOPY | CAPTUREBLT includes layered desktop windows.
                    if (!BitBlt(surface.context, 0, 0, desktop.Width, desktop.Height, screen, desktop.X, desktop.Y, 0x40CC0020))
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                    return surface;
                }
                catch
                {
                    surface.Dispose();
                    throw;
                }
            }
            finally
            {
                ReleaseDC(IntPtr.Zero, screen);
            }
        }

        public Graphics CreateGraphics()
        {
            return Graphics.FromHdc(context);
        }

        public void CopyTo(Bitmap image)
        {
            CopyTo(image, new Rectangle(Point.Empty, image.Size));
        }

        public void CopyTo(Bitmap image, Rectangle bounds)
        {
            using (Graphics graphics = Graphics.FromImage(image))
            {
                IntPtr target = graphics.GetHdc();
                try
                {
                    Copy(target, bounds, bounds.Location);
                }
                finally
                {
                    graphics.ReleaseHdc(target);
                }
            }
        }

        public IntPtr CreateBrush()
        {
            IntPtr brush = CreatePatternBrush(bitmap);
            if (brush == IntPtr.Zero)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            return brush;
        }

        public void Copy(IntPtr target, Rectangle bounds, Point origin)
        {
            if (bounds.Width > 0 && bounds.Height > 0 &&
                !BitBlt(target, bounds.X - origin.X, bounds.Y - origin.Y, bounds.Width, bounds.Height,
                    context, bounds.X, bounds.Y, 0x00CC0020)) // SRCCOPY
                throw new Win32Exception(Marshal.GetLastWin32Error());
        }

        public void Dispose()
        {
            SelectObject(context, previous);
            DeleteObject(bitmap);
            DeleteDC(context);
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern IntPtr GetDC(IntPtr window);
        [DllImport("user32.dll")]
        private static extern int ReleaseDC(IntPtr window, IntPtr context);
        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern IntPtr CreateCompatibleBitmap(IntPtr context, int width, int height);
        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern IntPtr CreatePatternBrush(IntPtr bitmap);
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
        private enum WindowAttribute
        {
            UseImmersiveDarkMode = 20,
            CornerPreference = 33,
            CaptionColor = 35,
            TextColor = 36,
        }

        private static readonly Color CaptionBackground = Color.FromArgb(49, 55, 52);
        private static readonly Color CaptionText = Color.FromArgb(238, 245, 241);
        private static readonly Color PictureBackground = Color.FromArgb(17, 21, 19);
        private static readonly Color PinColor = Color.FromArgb(94, 224, 163);
        private readonly Bitmap image;
        private readonly Icon pinIcon;

        public PinnedScreenshot(Bitmap image, Point position)
        {
            this.image = image;
            Rectangle area = Screen.FromPoint(position).WorkingArea;
            Text = CaptureLanguage.Text("置顶截图", "Pin screenshot");
            FormBorderStyle = FormBorderStyle.Sizable;
            StartPosition = FormStartPosition.Manual;
            AutoScaleMode = AutoScaleMode.None;
            ShowInTaskbar = true;
            TopMost = true;
            MinimumSize = new Size(260, 120);
            BackColor = SystemInformation.HighContrast ? SystemColors.Window : PictureBackground;
            pinIcon = CreatePinIcon();
            Icon = pinIcon;

            double scale = Math.Min(1.0, Math.Min((area.Width - 32.0) / image.Width, (area.Height - 64.0) / image.Height));
            ClientSize = new Size(Math.Max(1, (int)(image.Width * scale)), Math.Max(1, (int)(image.Height * scale)));
            Location = new Point(Math.Max(area.Left, Math.Min(position.X, area.Right - Width)),
                Math.Max(area.Top, Math.Min(position.Y, area.Bottom - Height)));
            Controls.Add(new PictureBox
            {
                AccessibleName = CaptureLanguage.Text("置顶的截图", "Pinned screenshot"), Dock = DockStyle.Fill,
                Image = image, SizeMode = PictureBoxSizeMode.Zoom,
            });
        }

        protected override void OnHandleCreated(EventArgs args)
        {
            base.OnHandleCreated(args);
            if (SystemInformation.HighContrast)
                return;
            SetWindowAttribute(WindowAttribute.UseImmersiveDarkMode, 1);
            SetWindowAttribute(WindowAttribute.CornerPreference, 2);
            SetWindowAttribute(WindowAttribute.CaptionColor, ColorTranslator.ToWin32(CaptionBackground));
            SetWindowAttribute(WindowAttribute.TextColor, ColorTranslator.ToWin32(CaptionText));
        }

        private void SetWindowAttribute(WindowAttribute attribute, int value)
        {
            // Older Windows versions fall back to their own caption and corner styles.
            DwmSetWindowAttribute(Handle, attribute, ref value, sizeof(int));
        }

        private static Icon CreatePinIcon()
        {
            using (var bitmap = new Bitmap(32, 32))
            {
                using (Graphics graphics = Graphics.FromImage(bitmap))
                using (var pen = new Pen(PinColor, 1.7f) { LineJoin = LineJoin.Round, StartCap = LineCap.Round, EndCap = LineCap.Round })
                {
                    graphics.SmoothingMode = SmoothingMode.AntiAlias;
                    graphics.ScaleTransform(2, 2);
                    CaptureToolbar.DrawPin(graphics, pen);
                }
                IntPtr handle = bitmap.GetHicon();
                try
                {
                    using (Icon icon = Icon.FromHandle(handle))
                        return (Icon)icon.Clone();
                }
                finally
                {
                    DestroyIcon(handle);
                }
            }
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
            {
                pinIcon.Dispose();
                image.Dispose();
            }
        }

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr handle, WindowAttribute attribute, ref int value, int size);

        [DllImport("user32.dll")]
        private static extern bool DestroyIcon(IntPtr handle);
    }
}
