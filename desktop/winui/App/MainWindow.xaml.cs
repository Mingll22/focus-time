using System;
using System.Globalization;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using WinRT.Interop;
using Windows.Graphics;
using Windows.Storage;
using Windows.Storage.Pickers;

namespace FocusTime.WinUI;

public sealed partial class MainWindow : Window
{
    private readonly Core core;
    private readonly NativeDesktop desktop;
    private readonly Func<object, Task> saveAppearance;
    private readonly DispatcherQueueTimer heartbeat;
    private bool ready, closed, ticking, active = true, dateChange;
    private string page = "today";
    private int generation, ticks;
    private bool paused;
    private DateTime start, end, day;
    private string theme, palette;
    private bool twelveHour, reduceMotion, solidPanels;
    private string trendStyle, hoursStyle;

    internal MainWindow(Core core, NativeDesktop desktop, JsonElement appearance, Func<object, Task> saveAppearance)
    {
        this.core = core;
        this.desktop = desktop;
        this.saveAppearance = saveAppearance;
        theme = appearance.Text("theme") ?? "system";
        palette = appearance.Text("palette") ?? "soft";
        twelveHour = appearance.Flag("twelve_hour");
        reduceMotion = appearance.Flag("reduce_motion");
        solidPanels = appearance.Flag("solid_panels");
        trendStyle = appearance.Text("trend_style") ?? "bar";
        hoursStyle = appearance.Text("hours_style") ?? "bar";

        InitializeComponent();
        Title = "Focus Time · WinUI 3";
        IntPtr hwnd = WindowNative.GetWindowHandle(this);
        uint dpi = GetDpiForWindow(hwnd);
        AppWindow.ResizeClient(new SizeInt32((int)(1200 * dpi / 96), (int)(820 * dpi / 96)));
        Root.ActualThemeChanged += (_, _) => UpdateFrame();
        ApplyAppearance();
        day = end = Data.BeijingNow.Date;
        start = end.AddDays(-6);
        ApplyDates();
        TrendLine.IsChecked = trendStyle == "line";
        HoursLine.IsChecked = hoursStyle == "line";
        InitializeTimeline();
        heartbeat = DispatcherQueue.CreateTimer();
        heartbeat.Interval = TimeSpan.FromSeconds(2);
        heartbeat.Tick += Heartbeat;
        Root.SizeChanged += (_, args) => ResizeLayout(args.NewSize.Width, args.NewSize.Height);
        Activated += (_, args) => active = args.WindowActivationState != WindowActivationState.Deactivated;
        Closed += (_, _) =>
        {
            closed = true;
            ready = false;
            generation++;
            heartbeat.Stop();
            StopTimelineTimers();
            _ = FlushBeforeClose();
        };
        ready = true;
        heartbeat.Start();
        Root.Loaded += FirstLoad;
    }

    private async void FirstLoad(object sender, RoutedEventArgs args)
    {
        Root.Loaded -= FirstLoad;
        await Guard(async () =>
        {
            await UpdateStatus();
            await ReadPage();
        });
    }

    private async Task FlushBeforeClose()
    {
        try { await FlushAsync(); }
        catch (Exception error) { desktop.Warn("保存备注失败。" + error.Message); }
    }

    private async void Heartbeat(DispatcherQueueTimer sender, object args)
    {
        if (closed || !active || ticking)
            return;
        ticking = true;
        try
        {
            await Guard(UpdateStatus);
            if (++ticks % 8 == 0)
            {
                if (page == "timeline" && timelineAutoRefresh)
                    await Guard(() => LoadTimelineAsync(false, refresh: true));
                else if (page == "today" && day == Data.BeijingNow.Date ||
                         page is "analysis" or "activity" && end == Data.BeijingNow.Date)
                    await Guard(ReadPage);
            }
        }
        finally { ticking = false; }
    }

    private async Task UpdateStatus()
    {
        var status = await core.GetAsync("/api/status");
        if (closed) return;
        string state = status.Text("state") ?? "unknown";
        paused = status.Field("settings").Flag("paused");
        TrackingText.Text = paused ? "已暂停" : StateName(state);
        TrackingDot.Fill = ResourceBrush(paused ? "PausedBrush" :
            state is "offline" or "unknown" ? "MutedBrush" : "AccentBrush");
        ToolTipService.SetToolTip(TrackingButton, status.Text("error") ?? (paused ? "继续采集" : "暂停采集"));
        SessionTime.Text = Clock(status.Number("session_seconds"));
        SessionStart.Text = status.Field("session_started_at").ValueKind == JsonValueKind.Number
            ? "开始于 " + FormatTime(Data.Beijing(status.Number("session_started_at"))) : "等待有效输入";
        goalMinutes = status.Field("settings").Number("daily_goal_minutes");
        if (page == "today" && todayLoaded)
            UpdateProgress(lastTotal);
    }

    private async void ToggleTracking(object sender, RoutedEventArgs args)
    {
        TrackingButton.IsEnabled = false;
        await Guard(async () =>
        {
            await core.PostAsync(paused ? "/api/resume" : "/api/pause", new { });
            await UpdateStatus();
            if (page == "today") await ReadPage();
        });
        TrackingButton.IsEnabled = true;
    }

    private async void Navigate(object sender, RoutedEventArgs args)
    {
        if (!ready || sender is not RadioButton { Tag: string key } || page == key)
            return;
        var previous = page;
        page = key;
        generation++;
        Feedback.IsOpen = false;
        TodayPage.Visibility = VisibilityFor(key == "today");
        AnalysisPage.Visibility = VisibilityFor(key == "analysis");
        ActivityPage.Visibility = VisibilityFor(key == "activity");
        TimelinePage.Visibility = VisibilityFor(key == "timeline");
        SettingsPage.Visibility = VisibilityFor(key == "settings");
        DateTools.Visibility = VisibilityFor(key is "today" or "analysis" or "activity");
        SingleDayTools.Visibility = VisibilityFor(key == "today");
        RangeTools.Visibility = VisibilityFor(key is "analysis" or "activity");
        PageTitle.Text = key switch { "today" => "今天", "analysis" => "统计分析", "activity" => "输入活动", "timeline" => "截图和备注", _ => "设置" };
        await Guard(async () =>
        {
            if (previous == "timeline") await FlushAsync();
            if (!closed && page == key) await ReadPage();
        });
    }

    private Task ReadPage() => page switch
    {
        "today" => ReadTodayAsync(++generation),
        "analysis" => ReadAnalysisAsync(++generation),
        "activity" => ReadActivityAsync(++generation),
        "timeline" => LoadTimelineAsync(false, refresh: true),
        _ => ShowSettingsAsync()
    };

    private bool RequestIsCurrent(int request) => !closed && generation == request;

    private void ResizeLayout(double width, double height)
    {
        Frame.Margin = new Thickness(width < 950 ? 12 : 24, 18, width < 950 ? 12 : 24, 22);
        bool stacked = height >= 1000 || width < 850;
        Grid.SetColumnSpan(ProgressCard, stacked ? 2 : 1);
        Grid.SetColumn(RhythmCard, stacked ? 0 : 1);
        Grid.SetColumnSpan(RhythmCard, stacked ? 2 : 1);
        Grid.SetRow(RhythmCard, stacked ? 1 : 0);
        TimelineListColumn.Width = new GridLength(Math.Max(252, Math.Min(width - 400, (width - 48) / 4)));
    }

    private void ApplyDates()
    {
        dateChange = true;
        var today = new DateTimeOffset(Data.BeijingNow.Date, TimeSpan.Zero);
        DayDate.MaxDate = StartDate.MaxDate = EndDate.MaxDate = today;
        DayDate.Date = new DateTimeOffset(day, TimeSpan.Zero);
        StartDate.Date = new DateTimeOffset(start, TimeSpan.Zero);
        EndDate.Date = new DateTimeOffset(end, TimeSpan.Zero);
        NextDayButton.IsEnabled = day < today.Date;
        dateChange = false;
    }

    private async void DayChanged(CalendarDatePicker sender, CalendarDatePickerDateChangedEventArgs args)
    {
        if (!ready || dateChange || args.NewDate is not { } date) return;
        await SelectDay(date.Date);
    }

    private async void PreviousDay(object sender, RoutedEventArgs args) => await SelectDay(day.AddDays(-1));
    private async void NextDay(object sender, RoutedEventArgs args) => await SelectDay(day.AddDays(1));

    private async Task SelectDay(DateTime date)
    {
        if (date > Data.BeijingNow.Date) return;
        day = date;
        ApplyDates();
        await Guard(ReadPage);
    }

    private async void RangeChanged(CalendarDatePicker sender, CalendarDatePickerDateChangedEventArgs args)
    {
        if (!ready || dateChange || StartDate.Date is not { } first || EndDate.Date is not { } last) return;
        if (first.Date > last.Date || (last.Date - first.Date).Days >= 366)
        {
            Notify("请选择不超过 366 天的有效日期范围", InfoBarSeverity.Warning);
            ApplyDates();
            return;
        }
        start = first.Date;
        end = last.Date;
        beforeHeat = null;
        selectedHeat = null;
        await Guard(ReadPage);
    }

    private async void SetRange(object sender, RoutedEventArgs args)
    {
        end = Data.BeijingNow.Date;
        start = end.AddDays(1 - int.Parse((string)((Button)sender).Tag, CultureInfo.InvariantCulture));
        beforeHeat = null;
        selectedHeat = null;
        ApplyDates();
        await Guard(ReadPage);
    }

    private async void RefreshReport(object sender, SelectionChangedEventArgs args)
    {
        if (ready) await Guard(ReadPage);
    }

    private async Task Guard(Func<Task> action)
    {
        try { await action(); }
        catch (Exception error)
        {
            if (!closed)
                Notify(error.Message, InfoBarSeverity.Error);
        }
    }

    private void Notify(string text, InfoBarSeverity severity = InfoBarSeverity.Success)
    {
        Feedback.Severity = severity;
        Feedback.Message = text;
        Feedback.IsOpen = true;
    }

    private void UpdateFrame()
    {
        int dark = Root.ActualTheme == ElementTheme.Dark ? 1 : 0;
        DwmSetWindowAttribute(WindowNative.GetWindowHandle(this), 20, ref dark, sizeof(int));
    }

    private void ApplyAppearance()
    {
        Root.RequestedTheme = theme switch { "light" => ElementTheme.Light, "dark" => ElementTheme.Dark, _ => ElementTheme.Default };
        UpdateFrame();
        Root.Background = palette == "clear" ? ResourceBrush("CanvasBrush") :
            new SolidColorBrush(Root.ActualTheme == ElementTheme.Dark
                ? Windows.UI.Color.FromArgb(255, 27, 36, 31)
                : Windows.UI.Color.FromArgb(255, 242, 245, 242));
    }

    private string RangeQuery => $"start={start.DateKey()}&end={end.DateKey()}";
    private string FormatTime(DateTime value) => value.ToString(twelveHour ? "tt h:mm" : "HH:mm", CultureInfo.GetCultureInfo("zh-CN"));
    private static string Clock(double seconds) => TimeSpan.FromSeconds(Math.Max(0, seconds)).ToString(@"hh\:mm\:ss");
    private static string Duration(double seconds) => seconds < 3600
        ? $"{Math.Max(0, (int)(seconds / 60))} 分钟" : $"{(int)(seconds / 3600)} 小时 {(int)(seconds / 60) % 60} 分钟";
    private static string StateName(string state) => state switch
    {
        "active" => "记录中", "away" => "已离开", "locked" => "已锁屏", "paused" => "已暂停",
        "offline" => "未记录", _ => "状态未知"
    };
    private static Visibility VisibilityFor(bool visible) => visible ? Visibility.Visible : Visibility.Collapsed;
    private Brush ResourceBrush(string key) => (Brush)((ResourceDictionary)Application.Current.Resources.MergedDictionaries[1]
            .ThemeDictionaries[Root.ActualTheme == ElementTheme.Dark ? "Dark" : "Light"])[key];

    private FileOpenPicker OpenPicker(params string[] extensions)
    {
        var picker = new FileOpenPicker();
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        foreach (string extension in extensions) picker.FileTypeFilter.Add(extension);
        return picker;
    }

    private async Task<StorageFile> SavePickerAsync(string name, string label, string extension)
    {
        var picker = new FileSavePicker { SuggestedFileName = name };
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        picker.FileTypeChoices.Add(label, new[] { extension });
        return await picker.PickSaveFileAsync();
    }

    private async Task<string> FolderAsync()
    {
        var picker = new FolderPicker();
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(this));
        picker.FileTypeFilter.Add("*");
        return (await picker.PickSingleFolderAsync())?.Path;
    }

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr window);
    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr window, uint attribute, ref int value, int size);
}
