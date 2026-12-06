using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.Linq;
using System.Text.Json;
using System.Windows.Forms;
using FocusTime.WinUI;

namespace FocusTimeDraft;

internal sealed partial class SelectionOverlay
{
    private bool editingExisting;
    private Control editorPinButton;

    public static Bitmap EditorPreview(Bitmap image, Rectangle screen, out Rectangle area)
    {
        double factor = Math.Min(1, Math.Min((screen.Width - 64.0) / image.Width, (screen.Height - 176.0) / image.Height));
        var size = new Size(Math.Max(1, (int)Math.Round(image.Width * factor)),
                            Math.Max(1, (int)Math.Round(image.Height * factor)));
        area = new Rectangle(new Point((screen.Width - size.Width) / 2, (screen.Height - size.Height) / 2 - 28), size);
        var preview = new Bitmap(screen.Width, screen.Height, PixelFormat.Format24bppRgb);
        using var graphics = Graphics.FromImage(preview);
        graphics.Clear(Color.FromArgb(45, 54, 49));
        graphics.InterpolationMode = InterpolationMode.HighQualityBicubic;
        graphics.DrawImage(image, area);
        return preview;
    }

    public void OpenEditor(Rectangle area, JsonElement marks, Size original)
    {
        editingExisting = true;
        Text = "Focus Time 涂鸦";
        AccessibleName = "编辑已有截图";
        Selection = area;
        selected = true;
        noteButton.Enabled = false;
        editorPinButton.Enabled = false;
        if (marks.ValueKind == JsonValueKind.Array)
        {
            foreach (var mark in marks.EnumerateArray())
                annotations.Add(Annotation.FromStored(mark, area.Location, area.Width / (double)original.Width,
                    area.Height / (double)original.Height));
        }
        ShowToolbar();
        UpdateCursor(PointToClient(Cursor.Position));
    }

    public JsonElement ExportEditedAnnotations(Size original)
    {
        double x = original.Width / (double)Selection.Width;
        double y = original.Height / (double)Selection.Height;
        var serialized = JsonSerializer.SerializeToElement(ExportAnnotations());
        return JsonSerializer.SerializeToElement(serialized.EnumerateArray().Select(mark =>
        {
            var points = mark.Field("points").EnumerateArray()
                .Select(p => new { x = p.Number("x") * x, y = p.Number("y") * y }).ToArray();
            string tool = mark.Text("tool"), color = mark.Text("color");
            if (tool == "text")
            {
                return (object)new { tool, color, points, text = mark.Text("text"), lines = mark.Field("lines"),
                    font_pt = mark.Number("font_pt") * y };
            }
            return new { tool, color, points, weight = mark.Number("weight") * x };
        }));
    }

    public Bitmap RenderEditedImage(Bitmap original, JsonElement marks)
    {
        var image = new Bitmap(original.Width, original.Height, PixelFormat.Format24bppRgb);
        try
        {
            using (var graphics = Graphics.FromImage(image))
                graphics.DrawImageUnscaled(original, 0, 0);
            using var surface = new PreviewSurface(image);
            using (var graphics = surface.CreateGraphics())
            {
                graphics.SmoothingMode = SmoothingMode.AntiAlias;
                foreach (var mark in marks.EnumerateArray())
                {
                    using var annotation = Annotation.FromStored(mark, Point.Empty, 1, 1);
                    annotation.Paint(graphics, inkPen, arrowPen);
                }
            }
            surface.CopyTo(image);
            return image;
        }
        catch
        {
            image.Dispose();
            throw;
        }
    }

    private sealed partial class Annotation
    {
        public static Annotation FromStored(JsonElement mark, Point offset, double x, double y)
        {
            var name = mark.Text("tool");
            if (!Enum.TryParse<Tool>(name, true, out var tool) || tool == Tool.Selection)
                throw new ArgumentException("无法读取涂鸦工具：" + name);
            var color = ColorTranslator.FromHtml(mark.Text("color"));
            var points = mark.Field("points").EnumerateArray().Select(p => new Point(
                (int)Math.Round(Math.Clamp(p.Number("x") * x, -1_000_000, 1_000_000)) + offset.X,
                (int)Math.Round(Math.Clamp(p.Number("y") * y, -1_000_000, 1_000_000)) + offset.Y)).ToArray();
            if (tool == Tool.Text)
            {
                var text = mark.Text("text").Replace("\n", "\r\n");
                var lines = mark.Field("lines").As<string[]>();
                int width = Math.Max(1, points[1].X - points[0].X);
                int height = Math.Max(1, points[1].Y - points[0].Y);
                double font = mark.Number("font_pt");
                float size = (float)Math.Clamp(font > 0 ? font * y : height / (lines.Length * 1.65), 1, 1200);
                var area = new Rectangle(points[0], new Size(width, height));
                return new Annotation(text, string.Join("\r\n", lines), color, size,
                    Rectangle.Inflate(area, 2, 2), area.Location, area.Size);
            }
            var annotation = new Annotation(tool, color, (float)Math.Clamp(mark.Number("weight") * x, 0.25, 1024), points[0]);
            if (tool == Tool.Brush)
            {
                for (int i = 1; i < points.Length; i++)
                    annotation.MoveTo(points[i]);
            }
            else
                annotation.SetPoints(points[0], points[1]);
            return annotation;
        }
    }
}
