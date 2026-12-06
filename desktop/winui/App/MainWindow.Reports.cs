using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Windows.Foundation;

namespace FocusTime.WinUI;

public sealed partial class MainWindow
{
    private sealed record EventRow(string When, string Kind, string Details, string Origin);
    private EventRow[] events = Array.Empty<EventRow>();
    private JsonElement intervals;
    private double goalMinutes = 240, lastTotal;
    private bool todayLoaded;
    private DateTime heatStart = FirstHalfDate(Data.BeijingNow);
    private (DateTime Start, DateTime End)? beforeHeat;
    private DateTime? selectedHeat;
    private DateTime loadedHeat;
    private DateTime heatThrough;
    private JsonElement heatDays;

    private async Task ReadTodayAsync(int request)
    {
        DateTime date = day;
        string key = date.DateKey();
        int span = int.Parse(SelectedTag(RhythmRange, "1"), CultureInfo.InvariantCulture);
        Task<JsonElement> snapshot = core.GetAsync("/api/day?date=" + key);
        Task<JsonElement> summary = core.GetAsync($"/api/report?start={key}&end={key}");
        Task<JsonElement> rhythm = span == 1 ? summary :
            core.GetAsync($"/api/report?start={date.AddDays(1 - span).DateKey()}&end={key}");
        await Task.WhenAll(snapshot, summary, rhythm);
        if (!RequestIsCurrent(request)) return;
        PageTitle.Text = date == Data.BeijingNow.Date ? "今天" : date.ToString("yyyy年M月d日");
        intervals = snapshot.Result.Field("intervals");
        lastTotal = summary.Result.Number("total_seconds");
        todayLoaded = true;
        UpdateProgress(lastTotal);
        var values = rhythm.Result;
        if (span == 1)
        {
            RhythmTitle.Text = "当天的节奏";
            var hours = Numbers(values.Field("hours"));
            string[] names = { "凌晨", "上午", "下午", "晚上" };
            var parts = names.Select((name, index) =>
            {
                double seconds = hours.Skip(index * 6).Take(6).Sum();
                return new Chart.Datum(name, seconds / 3600, Duration(seconds));
            }).ToArray();
            SetChart(RhythmChart, parts, 6, "h", false);
        }
        else
        {
            RhythmTitle.Text = "每日专注时长";
            SetChart(RhythmChart, Days(values), 0, "h", false);
        }
        DrawDayStrip();
        DrawSessions();
    }

    private void UpdateProgress(double total)
    {
        TodayTotal.Text = Duration(total);
        TodayGoal.Text = "目标 " + Duration(goalMinutes * 60);
        double fraction = goalMinutes <= 0 ? 0 : Math.Clamp(total / (goalMinutes * 60), 0, .99999);
        if (fraction <= 0)
        {
            ProgressArc.Data = null;
            return;
        }
        double angle = 2 * Math.PI * fraction;
        var path = new PathFigure { StartPoint = new Point(97, 12) };
        path.Segments.Add(new ArcSegment
        {
            Point = new Point(97 + 85 * Math.Sin(angle), 97 - 85 * Math.Cos(angle)),
            Size = new Size(85, 85), IsLargeArc = fraction > .5, SweepDirection = SweepDirection.Clockwise
        });
        var geometry = new PathGeometry();
        geometry.Figures.Add(path);
        ProgressArc.Data = geometry;
    }

    private void DrawDayStrip()
    {
        DayStrip.Children.Clear();
        DayStrip.ColumnDefinitions.Clear();
        double elapsed = 0;
        foreach (var interval in intervals.EnumerateArray())
        {
            string kind = interval.Text("kind");
            double length = interval.Number("end") - interval.Number("start");
            if (length <= 0) continue;
            Brush brush = ResourceBrush(kind switch
            {
                "active" => "AccentBrush", "paused" => "PausedBrush", "locked" => "MutedBrush",
                "away" => "TrackBrush", _ => "LineBrush"
            });
            var segment = new Border { Background = brush, CornerRadius = new CornerRadius(2) };
            ToolTipService.SetToolTip(segment, FormatTime(Data.Beijing(interval.Number("start"))) + "–" +
                FormatTime(Data.Beijing(interval.Number("end"))) + " " + StateName(kind));
            AddSegment(length, segment);
            elapsed += length;
        }
        if (elapsed < 86400)
            AddSegment(86400 - elapsed, new Border { Background = ResourceBrush("CanvasBrush") });
    }

    private void AddSegment(double length, Border segment)
    {
        Grid.SetColumn(segment, DayStrip.ColumnDefinitions.Count);
        DayStrip.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(length, GridUnitType.Star) });
        DayStrip.Children.Add(segment);
    }

    private void FilterSessions(object sender, SelectionChangedEventArgs args)
    {
        if (ready && todayLoaded) DrawSessions();
    }

    private void DrawSessions()
    {
        SessionRows.Children.Clear();
        string filter = SelectedTag(SessionFilter, "");
        foreach (var entry in intervals.EnumerateArray().Where(value => filter.Length == 0 || value.Text("kind") == filter))
        {
            string startTime = FormatTime(Data.Beijing(entry.Number("start")));
            string endTime = FormatTime(Data.Beijing(entry.Number("end")));
            SessionRows.Children.Add(new TextBlock
            {
                Text = $"{startTime}–{endTime}　{StateName(entry.Text("kind"))}　{Duration(entry.Number("end") - entry.Number("start"))}",
                Margin = new Thickness(0, 3, 0, 3)
            });
        }
    }

    private async Task ReadAnalysisAsync(int request)
    {
        DateTime first = start, last = end;
        DateTime half = heatStart;
        DateTime until = new[] { half.AddMonths(6).AddDays(-1), Data.BeijingNow.Date }.Min();
        Task<JsonElement> stats = core.GetAsync("/api/report?" + RangeQuery);
        bool updatedHeat = loadedHeat != half || heatThrough != until;
        Task<JsonElement> heat = updatedHeat ? core.GetAsync($"/api/report?start={half.DateKey()}&end={until.DateKey()}") : null;
        var summaries = await stats;
        if (!RequestIsCurrent(request)) return;
        ReportSummary.Text = $"总计 {Duration(summaries.Number("total_seconds"))}　日均 {Duration(summaries.Number("active_day_average_seconds"))}　最长 {Duration(summaries.Number("longest_seconds"))}";
        var hourly = Numbers(summaries.Field("hours"));
        bool single = first == last;
        var trend = single ? Hours(hourly, last == Data.BeijingNow.Date ? Data.BeijingNow.Hour + 1 : 24) : Days(summaries);
        SetChart(TrendChart, trend, single ? 60 : 0, single ? "分" : "h", TrendLine.IsChecked == true);
        SetChart(HourChart, Hours(Numbers(summaries.Field("hour_average_seconds")), 24), 60, "分", HoursLine.IsChecked == true);
        if (heat is not null)
        {
            var values = await heat;
            if (!RequestIsCurrent(request)) return;
            heatDays = values.Field("days");
            loadedHeat = half;
            heatThrough = until;
        }
        DrawHeatMap();
    }

    private static DateTime FirstHalfDate(DateTime date) => new(date.Year, date.Month <= 6 ? 1 : 7, 1);

    private void DrawHeatMap()
    {
        HeatMap.Children.Clear();
        HeatMap.ColumnDefinitions.Clear();
        HeatMap.RowDefinitions.Clear();
        HalfLabel.Text = $"{heatStart.Year} 年{(heatStart.Month == 1 ? "上" : "下")}半年";
        NextHalfButton.IsEnabled = heatStart < FirstHalfDate(Data.BeijingNow);
        ClearDayButton.Visibility = VisibilityFor(beforeHeat.HasValue);
        var values = heatDays.EnumerateArray().ToDictionary(value => value.Text("date"), value => value.Number("active_seconds"));
        int offset = ((int)heatStart.DayOfWeek + 6) % 7;
        int last = (heatStart.AddMonths(6) - heatStart).Days;
        for (int i = 0; i < (last + offset + 6) / 7; i++)
            HeatMap.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(27) });
        for (int i = 0; i < 7; i++)
            HeatMap.RowDefinitions.Add(new RowDefinition { Height = new GridLength(24) });
        for (int index = 0; index < last; index++)
        {
            DateTime date = heatStart.AddDays(index);
            bool future = date > Data.BeijingNow.Date;
            double amount = values.GetValueOrDefault(date.DateKey());
            var button = new Button
            {
                Content = amount > 0 ? Math.Round(amount / 3600, MidpointRounding.AwayFromZero).ToString() : "",
                Padding = new Thickness(0), MinWidth = 0, MinHeight = 0, Width = 27, Height = 24,
                BorderThickness = new Thickness(selectedHeat == date ? 2 : 0), BorderBrush = ResourceBrush("AccentBrush"),
                CornerRadius = new CornerRadius(3), FontSize = 11, IsEnabled = !future,
                Background = amount > 0 ? ResourceBrush(amount >= 7200 ? "AccentBrush" : "TintBrush") : ResourceBrush("CanvasBrush"),
                Foreground = ResourceBrush(amount >= 7200 ? "OnAccentBrush" : "InkBrush")
            };
            string label = $"{date.DateKey()}　{Duration(amount)}";
            AutomationProperties.SetName(button, label);
            ToolTipService.SetToolTip(button, label);
            button.Click += async (_, _) => await Guard(() => SetHeatDayAsync(date));
            Grid.SetColumn(button, (index + offset) / 7);
            Grid.SetRow(button, (index + offset) % 7);
            HeatMap.Children.Add(button);
        }
    }

    private async Task SetHeatDayAsync(DateTime date)
    {
        if (selectedHeat == date)
        {
            await ClearHeatAsync();
            return;
        }
        beforeHeat ??= (start, end);
        selectedHeat = date;
        start = end = date;
        ApplyDates();
        await ReadPage();
    }

    private async void ClearHeatDay(object sender, RoutedEventArgs args) => await Guard(ClearHeatAsync);
    private async Task ClearHeatAsync()
    {
        if (beforeHeat is { } previous)
            (start, end) = previous;
        beforeHeat = null;
        selectedHeat = null;
        ApplyDates();
        await ReadPage();
    }

    private async void PreviousHalf(object sender, RoutedEventArgs args)
    {
        heatStart = heatStart.AddMonths(-6);
        await Guard(ReadPage);
    }

    private async void NextHalf(object sender, RoutedEventArgs args)
    {
        if (heatStart >= FirstHalfDate(Data.BeijingNow)) return;
        heatStart = heatStart.AddMonths(6);
        await Guard(ReadPage);
    }

    private async void ChartMode(object sender, RoutedEventArgs args)
    {
        trendStyle = TrendLine.IsChecked == true ? "line" : "bar";
        hoursStyle = HoursLine.IsChecked == true ? "line" : "bar";
        await Guard(async () =>
        {
            await PersistAppearanceAsync();
            await ReadPage();
        });
    }

    private async Task ReadActivityAsync(int request)
    {
        string range = RangeQuery;
        string kind = SelectedTag(EventKind, "all");
        var totals = core.GetAsync("/api/input-summary?" + range);
        var rows = core.GetAsync($"/api/events?{range}&view=activity&category={kind}");
        await Task.WhenAll(totals, rows);
        if (!RequestIsCurrent(request)) return;
        InputStats.Children.Clear();
        foreach (var entry in new[] { ("keyboard", "键盘按下"), ("clicks", "鼠标点击"), ("wheel", "滚轮") })
        {
            var group = new StackPanel { Spacing = 4 };
            group.Children.Add(new TextBlock { Text = entry.Item2, Foreground = ResourceBrush("MutedBrush") });
            group.Children.Add(new TextBlock { Text = $"{totals.Result.Number(entry.Item1):N0}", FontSize = 27 });
            InputStats.Children.Add(group);
        }
        events = rows.Result.Field("items").EnumerateArray().Select(value =>
        {
            string category = EventName(value.Text("kind"));
            string content = value.Text("key_name") ?? value.Text("mouse_button") ??
                (value.Field("wheel_delta").ValueKind == JsonValueKind.Number ? $"{value.Number("wheel_delta"):+0;-0;0}" : "");
            return new EventRow(Data.Beijing(value.Number("start")).DateKey() + " " +
                FormatTime(Data.Beijing(value.Number("start"))), category, content, (value.Flag("injected") || value.Number("injected") != 0) ? "注入" : "");
        }).ToArray();
        FilterEvents(null, null);
    }

    private static string EventName(string kind) => kind switch
    {
        "key_down" => "键盘按下", "key_up" => "键盘松开", "mouse_wheel" => "垂直滚轮",
        "mouse_wheel_horizontal" => "水平滚轮", _ => kind?.EndsWith("_down") == true ? "鼠标按下" : "鼠标松开"
    };

    private void FilterEvents(object sender, TextChangedEventArgs args)
    {
        if (!ready) return;
        string query = EventSearch.Text.Trim();
        EventList.ItemsSource = query.Length == 0 ? events : events.Where(value =>
            $"{value.When} {value.Kind} {value.Details} {value.Origin}".Contains(query, StringComparison.OrdinalIgnoreCase)).ToArray();
    }

    private static string SelectedTag(ComboBox combo, string defaultValue) =>
        (combo?.SelectedItem as ComboBoxItem)?.Tag as string ?? defaultValue;

    private static double[] Numbers(JsonElement values) => values.EnumerateArray().Select(value => value.GetDouble()).ToArray();
    private static Chart.Datum[] Days(JsonElement report) => report.Field("days").EnumerateArray().Select(value =>
    {
        double seconds = value.Number("active_seconds");
        return new Chart.Datum(value.Text("date")[5..], seconds / 3600, Duration(seconds));
    }).ToArray();
    private static Chart.Datum[] Hours(double[] hours, int count) => hours.Take(count).Select((seconds, index) =>
        new Chart.Datum($"{index:00}:00", seconds / 60, Duration(seconds))).ToArray();

    private void SetChart(Chart chart, IReadOnlyList<Chart.Datum> data, double max, string unit, bool line) =>
        chart.Set(data, max, unit, line, ResourceBrush("AccentBrush"),
            ResourceBrush("MutedBrush"), ResourceBrush("LineBrush"), ResourceBrush("PanelBrush"));
}
