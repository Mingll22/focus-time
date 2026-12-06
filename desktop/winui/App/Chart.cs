using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.Foundation;
using Windows.System;

namespace FocusTime.WinUI;

public sealed class Chart : UserControl
{
    internal sealed record Datum(string Label, double Value, string Detail);
    private IReadOnlyList<Datum> data = Array.Empty<Datum>();
    private readonly Canvas canvas = new() { Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };
    private readonly Border marker = new() { CornerRadius = new CornerRadius(6), Padding = new Thickness(8, 4, 8, 4), Visibility = Visibility.Collapsed };
    private readonly TextBlock hint = new() { FontSize = 12 };
    private Brush accent, ink, grid, panel;
    private double maximum, step;
    private bool line;
    private string unit;
    private int selected = -1;
    private const double Left = 33;

    public Chart()
    {
        Content = canvas;
        IsTabStop = true;
        UseSystemFocusVisuals = true;
        marker.Child = hint;
        canvas.SizeChanged += (_, _) => Draw();
        PointerMoved += (_, args) =>
        {
            if (step > 0) Show((int)((args.GetCurrentPoint(canvas).Position.X - Left) / step));
        };
        PointerExited += (_, _) => HideMarker();
        LostFocus += (_, _) => HideMarker();
        KeyDown += (_, args) =>
        {
            if (args.Key is VirtualKey.Left or VirtualKey.Right)
            {
                Show(selected + (args.Key == VirtualKey.Left ? -1 : 1));
                args.Handled = true;
            }
        };
        AutomationProperties.SetName(this, "图表，使用方向键查看数据");
    }

    internal void Set(IReadOnlyList<Datum> values, double max, string suffix, bool useLine,
        Brush accentBrush, Brush inkBrush, Brush gridBrush, Brush panelBrush)
    {
        data = values;
        maximum = max > 0 ? max : Math.Max(1, Math.Ceiling(values.MaxBy(x => x.Value)?.Value ?? 0));
        unit = suffix;
        line = useLine;
        accent = accentBrush;
        ink = inkBrush;
        grid = gridBrush;
        panel = panelBrush;
        Draw();
    }

    private void Draw()
    {
        double width = canvas.ActualWidth, height = canvas.ActualHeight;
        if (data.Count == 0 || width <= Left + 16 || height <= 35)
            return;
        canvas.Children.Clear();
        selected = -1;
        double bottom = height - 24, top = 9;
        step = (width - Left - 9) / data.Count;
        double Y(double value) => bottom - Math.Clamp(value / maximum, 0, 1) * (bottom - top);

        for (int i = 0; i <= 4; i++)
        {
            double value = maximum * i / 4, y = Y(value);
            canvas.Children.Add(new Line { X1 = Left, X2 = width - 9, Y1 = y, Y2 = y, Stroke = grid, StrokeThickness = 1 });
            Label($"{value:0.#}{unit}", 0, y - 7);
        }

        var points = new PointCollection();
        int every = Math.Max(1, (int)Math.Ceiling(38 / step));
        for (int index = 0; index < data.Count; index++)
        {
            double x = Left + (index + .5) * step, y = Y(data[index].Value);
            if (line)
                points.Add(new Point(x, y));
            else
            {
                double barWidth = Math.Min(56, Math.Max(1, step * .52));
                var bar = new Border
                {
                    Background = accent, CornerRadius = new CornerRadius(4, 4, 0, 0),
                    Width = barWidth, Height = Math.Max(data[index].Value > 0 ? 1 : 0, bottom - y)
                };
                Place(bar, x - barWidth / 2, y);
            }
            if (index % every == 0)
                Label(data[index].Label, x - 9, bottom + 5);
        }
        if (line)
        {
            canvas.Children.Add(new Polyline { Points = points, Stroke = accent, StrokeThickness = 2.2 });
            foreach (Point point in points)
                Place(new Ellipse { Width = 5, Height = 5, Fill = accent }, point.X - 2.5, point.Y - 2.5);
        }
        marker.Background = panel;
        marker.BorderBrush = grid;
        marker.BorderThickness = new Thickness(1);
        hint.Foreground = ink;
        marker.Visibility = Visibility.Collapsed;
        canvas.Children.Add(marker);
    }

    private void Label(string text, double x, double y) =>
        Place(new TextBlock { Text = text, FontSize = 10, Foreground = ink, IsHitTestVisible = false }, x, y);

    private void Place(FrameworkElement element, double x, double y)
    {
        Canvas.SetLeft(element, x);
        Canvas.SetTop(element, y);
        canvas.Children.Add(element);
    }

    private void Show(int index)
    {
        if (data.Count == 0 || !canvas.Children.Contains(marker))
            return;
        index = Math.Clamp(index, 0, data.Count - 1);
        if (selected == index && marker.Visibility == Visibility.Visible) return;
        selected = index;
        hint.Text = data[index].Label + "　" + data[index].Detail;
        marker.Visibility = Visibility.Visible;
        marker.Measure(new Size(double.PositiveInfinity, 32));
        Canvas.SetLeft(marker, Math.Clamp(Left + (index + .5) * step - marker.DesiredSize.Width / 2,
            0, Math.Max(0, canvas.ActualWidth - marker.DesiredSize.Width)));
        Canvas.SetTop(marker, 4);
        AutomationProperties.SetName(this, hint.Text);
    }

    private void HideMarker() => marker.Visibility = Visibility.Collapsed;
}
