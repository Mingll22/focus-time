using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.ComponentModel;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Input;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.Storage.Streams;
using VirtualKey = Windows.System.VirtualKey;

namespace FocusTime.WinUI;

public sealed partial class MainWindow
{
    internal sealed record Tag(string Id, string Name, string Color)
    {
        public Brush Background => new SolidColorBrush(ParseColor(Color));
        public Brush Foreground
        {
            get
            {
                var rgb = ParseColor(Color);
                return new SolidColorBrush(rgb.R * .299 + rgb.G * .587 + rgb.B * .114 > 158 ?
                    Microsoft.UI.Colors.Black : Microsoft.UI.Colors.White);
            }
        }
        public override string ToString() => Name;
    }

    internal sealed class TimelineRow : INotifyPropertyChanged
    {
        private JsonElement value;
        private bool marked;
        public TimelineRow(JsonElement value, bool draft = false) { this.value = value; Draft = draft; }
        public bool Draft { get; }
        public string Id => value.Text("id");
        public bool Unread => value.Flag("unread");
        public string Note => value.Text("note") ?? "";
        public string Path => value.Text("windows_path");
        public string ImageUrl => value.Text("url");
        public string Version => ImageUrl?.Split("?v=").LastOrDefault() ?? "0";
        public long Sequence => (long)value.Number("sequence");
        public string Title => Draft ? "新建记录" : string.IsNullOrWhiteSpace(Note) ? value.Text("name") : Note.Trim().Replace('\n', ' ').Replace('\r', ' ');
        public string Heading => Draft ? "" : $"{Data.Beijing(value.Number("created_at")):MM-dd HH:mm}　#{Sequence}";
        public string Marker => Draft ? "+" : marked ? "✓" : Unread ? "●" : "○";
        public double RowHeight => Draft ? 44 : 64;
        public Visibility ImageVisibility => VisibilityFor(Path is not null);
        public Tag[] Tags => value.Field("tags").ValueKind == JsonValueKind.Array ? value.Field("tags").As<Tag[]>() : Array.Empty<Tag>();
        public Tag[] TagLabels => Tags.Length <= 2 ? Tags : new[] { Tags[0], new Tag("", "+" + (Tags.Length - 1), "#E4E9E5") };
        public Visibility TagVisibility => VisibilityFor(Tags.Length != 0);
        public event PropertyChangedEventHandler PropertyChanged;
        public void Update(JsonElement row) { value = row; PropertyChanged?.Invoke(this, new PropertyChangedEventArgs("")); }
        public void Mark(bool on) { marked = on; PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(Marker))); }
    }

    private readonly TimelineRow draft = new(default, true);
    private readonly ObservableCollection<TimelineRow> timeline = new();
    private readonly List<string> selectedIds = new();
    private readonly SemaphoreSlim noteWrite = new(1);
    private TimelineRow selectedNode;
    private DispatcherQueueTimer searchTimer, noteTimer;
    private string before, tagFilter, noteFilter, unreadFilter, pendingDraftPath;
    private DateTimeOffset? timelineStart, timelineEnd;
    private bool loadingTimeline, programmaticSelection, resetTimeline, timelineAutoRefresh = true, fillingNote, draftDirty;
    private int filterGeneration, detailGeneration, noteGeneration;
    private string pendingDraftNote = "";
    private byte[] pendingImageBytes;
    private string pendingImageMime, pendingImageName;
    private string persistedDraftNote = "", persistedDraftPath;
    private ScrollViewer timelineScroll;

    private void InitializeTimeline()
    {
        timeline.Add(draft);
        TimelineList.ItemsSource = timeline;
        TimelineList.SelectedItem = draft;
        selectedNode = draft;
        searchTimer = DispatcherQueue.CreateTimer();
        searchTimer.IsRepeating = false;
        searchTimer.Interval = TimeSpan.FromMilliseconds(240);
        searchTimer.Tick += async (_, _) => await Guard(ResetTimelineAsync);
        noteTimer = DispatcherQueue.CreateTimer();
        noteTimer.IsRepeating = false;
        noteTimer.Interval = TimeSpan.FromMilliseconds(500);
        noteTimer.Tick += async (_, _) => await Guard(FlushAsync);
        TimelineList.Loaded += (_, _) =>
        {
            if (timelineScroll is null && FindScrollViewer(TimelineList) is { } scroll)
            {
                timelineScroll = scroll;
                scroll.ViewChanged += (_, _) =>
                {
                    if (page == "timeline" && !loadingTimeline && before is not null &&
                        scroll.ScrollableHeight > 0 && scroll.ScrollableHeight - scroll.VerticalOffset < 300)
                        _ = Guard(() => LoadTimelineAsync(true));
                };
            }
        };
        NoteInput.Paste += (_, args) =>
        {
            var data = Clipboard.GetContent();
            if (IsImageTransfer(data))
            {
                args.Handled = true;
                _ = Guard(() => ReceiveImage(data));
            }
        };
    }

    private void StopTimelineTimers()
    {
        searchTimer.Stop();
        noteTimer.Stop();
        searchTimer = noteTimer = null;
    }

    private static ScrollViewer FindScrollViewer(DependencyObject element)
    {
        if (element is ScrollViewer viewer) return viewer;
        for (int index = 0; index < VisualTreeHelper.GetChildrenCount(element); index++)
            if (FindScrollViewer(VisualTreeHelper.GetChild(element, index)) is { } child) return child;
        return null;
    }

    private string TimelineQuery(string cursor)
    {
        var query = new List<string> { "limit=30" };
        void Add(string key, string value) { if (!string.IsNullOrWhiteSpace(value)) query.Add(key + "=" + value.Esc()); }
        Add("before", cursor);
        Add("q", TimelineSearch.Text);
        Add("tag_id", tagFilter);
        Add("has_note", noteFilter);
        Add("unread", unreadFilter);
        Add("start", timelineStart?.Date.DateKey());
        Add("end", timelineEnd?.Date.DateKey());
        return "/api/draft/timeline?" + string.Join("&", query);
    }

    private async Task LoadTimelineAsync(bool more, bool refresh = false)
    {
        if (loadingTimeline)
        {
            if (!more && !refresh)
                resetTimeline = true;
            return;
        }
        if (more && before is null)
            return;
        loadingTimeline = true;
        int version = filterGeneration;
        MoreTimeline.IsEnabled = false;
        try
        {
            if (!more && timeline.Count == 1 && selectedNode == draft && !draftDirty)
                await ReadDraftAsync();
            var result = await core.GetAsync(TimelineQuery(more ? before : null));
            if (closed || version != filterGeneration || page != "timeline")
                return;

            var items = result.Field("items").EnumerateArray().ToArray();
            var fetched = items.Select(row => row.Text("id")).ToHashSet();
            if (!more)
            {
                if (!refresh)
                {
                    programmaticSelection = true;
                    timeline.Clear();
                    timeline.Add(draft);
                    TimelineList.SelectedItem = draft;
                    selectedNode = draft;
                    programmaticSelection = false;
                    await ShowNodeAsync(draft);
                }
                else if (items.Length != 0)
                {
                    double oldest = items[^1].Number("sequence");
                    foreach (var stale in timeline.Skip(1).Where(row => row.Sequence >= oldest && !fetched.Contains(row.Id)).ToArray())
                        if (selectedNode != stale)
                            timeline.Remove(stale);
                }
            }
            int index = more ? timeline.Count : 1;
            foreach (var item in items)
            {
                var row = timeline.Skip(1).FirstOrDefault(x => x.Id == item.Text("id"));
                if (row is null)
                {
                    row = new TimelineRow(item);
                    timeline.Insert(Math.Min(index, timeline.Count), row);
                }
                else
                {
                    bool changedImage = row.ImageUrl != item.Text("url");
                    bool changedNote = row.Note != item.Text("note");
                    row.Update(item);
                    if (row == selectedNode && !noteTimer.IsRunning && !fillingNote && (changedImage || changedNote))
                        await ShowNodeAsync(row, resetImage: changedImage, changeMode: false);
                }
                row.Mark(selectedIds.Contains(row.Id));
                index++;
            }
            if (more || !refresh || timeline.Count <= items.Length + 1)
                before = result.Text("next_before");
            MoreTimeline.Visibility = VisibilityFor(before is not null);
            MoreTimeline.Content = "加载更早记录";
        }
        catch
        {
            if (more)
            {
                MoreTimeline.Content = "加载失败，重试";
                MoreTimeline.Visibility = Visibility.Visible;
            }
            throw;
        }
        finally
        {
            MoreTimeline.IsEnabled = true;
            loadingTimeline = false;
            if (resetTimeline && !closed && page == "timeline")
            {
                resetTimeline = false;
                await LoadTimelineAsync(false);
            }
        }
    }

    private async Task ResetTimelineAsync()
    {
        filterGeneration++;
        await FlushAsync();
        await LoadTimelineAsync(false);
    }

    private async void TimelineRefresh(object sender, RoutedEventArgs args) =>
        await Guard(() => LoadTimelineAsync(false, refresh: true));
    private async void LoadMoreTimeline(object sender, RoutedEventArgs args) => await Guard(() => LoadTimelineAsync(true));
    private void TimelineSearchChanged(object sender, TextChangedEventArgs args)
    {
        if (!ready) return;
        searchTimer.Stop();
        searchTimer.Start();
    }

    private async void TimelineFilter(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var startBox = DateControl(timelineStart);
        var endBox = DateControl(timelineEnd);
        var notes = Choice("备注", ("不限备注", ""), ("有备注", "true"), ("无备注", "false"));
        var unread = Choice("阅读状态", ("不限", ""), ("未读", "true"), ("已读", "false"));
        SelectChoice(notes, noteFilter ?? "");
        SelectChoice(unread, unreadFilter ?? "");
        var tags = await ReadTagsAsync();
        var picker = new AutoSuggestBox { Header = "标签", PlaceholderText = "搜索并选择标签", TextMemberPath = "Name",
            Text = tags.FirstOrDefault(x => x.Id == tagFilter)?.Name ?? "" };
        string filter = tagFilter;
        picker.TextChanged += (_, change) =>
        {
            if (change.Reason != AutoSuggestionBoxTextChangeReason.UserInput) return;
            filter = null;
            picker.ItemsSource = tags.Where(x => x.Name.Contains(picker.Text.Trim(), StringComparison.CurrentCultureIgnoreCase)).ToArray();
        };
        picker.SuggestionChosen += (_, change) => filter = ((Tag)change.SelectedItem).Id;
        var auto = new ToggleSwitch { Header = "自动刷新", IsOn = timelineAutoRefresh };
        var body = new StackPanel { Spacing = 8 };
        var dates = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        dates.Children.Add(startBox);
        dates.Children.Add(endBox);
        body.Children.Add(dates);
        body.Children.Add(notes);
        body.Children.Add(unread);
        body.Children.Add(picker);
        body.Children.Add(auto);
        var dialog = Dialog("筛选时间轴", body, "应用");
        dialog.SecondaryButtonText = "清除筛选";
        dialog.PrimaryButtonClick += (_, eventArgs) =>
        {
            if (startBox.Date.HasValue != endBox.Date.HasValue || startBox.Date > endBox.Date)
            {
                eventArgs.Cancel = true;
                startBox.Header = "请选择有效的起止日期";
            }
        };
        var answer = await dialog.ShowAsync();
        if (answer == ContentDialogResult.None) return;
        bool apply = answer == ContentDialogResult.Primary;
        timelineStart = apply ? startBox.Date : null;
        timelineEnd = apply ? endBox.Date : null;
        noteFilter = apply ? SelectedTag(notes, "") : null;
        unreadFilter = apply ? SelectedTag(unread, "") : null;
        tagFilter = apply ? filter : null;
        timelineAutoRefresh = auto.IsOn;
        await ResetTimelineAsync();
    });

    private async void SelectTimelineItem(object sender, SelectionChangedEventArgs args)
    {
        if (!ready || programmaticSelection || TimelineList.SelectedItem is not TimelineRow row || row == selectedNode)
            return;
        TimelineRow previous = selectedNode;
        int request = ++detailGeneration;
        await Guard(async () =>
        {
            await FlushAsync();
            if (closed || detailGeneration != request) return;
            if (selectedNode == previous) selectedNode = row;
            await ShowNodeAsync(row);
        });
    }

    private void ClickTimelineItem(object sender, ItemClickEventArgs args)
    {
        if (!ready || BatchMode.IsChecked != true || args.ClickedItem is not TimelineRow { Draft: false } row ||
            row != selectedNode)
            return;
        if (!selectedIds.Remove(row.Id))
            selectedIds.Add(row.Id);
        row.Mark(selectedIds.Contains(row.Id));
        UpdateTimelineActions();
    }

    private void ChangeBatchMode(object sender, RoutedEventArgs args)
    {
        selectedIds.Clear();
        foreach (var row in timeline) row.Mark(false);
        UpdateTimelineActions();
    }

    private void UpdateTimelineActions()
    {
        bool isDraft = selectedNode == draft;
        bool batch = BatchMode.IsChecked == true;
        SaveNodeButton.Visibility = VisibilityFor(isDraft);
        CopyNodeButton.Visibility = ExportNodeButton.Visibility = VisibilityFor(!isDraft || batch);
        CopyNodeButton.IsEnabled = ExportNodeButton.IsEnabled = !batch || selectedIds.Count != 0;
        CopyNodeButton.Content = batch ? $"复制 ({selectedIds.Count})" : "复制";
        DeleteNodeButton.Visibility = VisibilityFor(!isDraft && !batch);
        SetNodeTagsButton.Visibility = VisibilityFor(!isDraft);
    }

    private async Task ShowNodeAsync(TimelineRow node, bool resetImage = true, bool changeMode = true)
    {
        if (closed || selectedNode != node)
            return;
        int request = ++detailGeneration;
        fillingNote = true;
        try
        {
            DetailTitle.Text = node.Draft ? "新建记录" : $"#{node.Sequence} · {node.Heading.Split('　')[0]}";
            NoteInput.Text = node.Draft ? pendingDraftNote : node.Note;
            if (changeMode)
            {
                ReadNoteButton.IsChecked = !node.Draft;
                EditNoteButton.IsChecked = node.Draft;
            }
            DetailTags.Children.Clear();
            foreach (Tag tag in node.Tags) DetailTags.Children.Add(TagChip(tag));
            UpdateTimelineActions();
        }
        finally { fillingNote = false; }

        ApplyNoteMode();
        if (resetImage) DetailImage.Height = 270;
        string path = node.Draft ? pendingDraftPath : node.Path;
        bool hasImage = path is not null || node.Draft && pendingImageBytes is not null;
        ChooseNodeImageButton.Visibility = VisibilityFor(!hasImage);
        EditImageButton.Visibility = VisibilityFor(!node.Draft && hasImage);
        ZoomNodeButton.Visibility = ImagePanel.Visibility = ImageDivider.Visibility = VisibilityFor(hasImage);
        RemoveDraftImageButton.Visibility = VisibilityFor(node.Draft && hasImage);
        if (resetImage || !hasImage)
            DetailImage.Source = null;
        if (!hasImage || !resetImage && DetailImage.Source is not null)
            return;
        var bitmap = node.Draft && pendingImageBytes is not null ? await LoadBitmapAsync(pendingImageBytes)
            : await LoadBitmapAsync(path, 1350);
        if (!closed && request == detailGeneration && selectedNode == node) DetailImage.Source = bitmap;
    }

    private async void NoteMode(object sender, RoutedEventArgs args)
    {
        if (!ready || fillingNote) return;
        if (ReadNoteButton.IsChecked == true) await Guard(FlushAsync);
        ApplyNoteMode();
    }

    private void ApplyNoteMode()
    {
        bool reading = ReadNoteButton.IsChecked == true;
        MarkdownPane.Visibility = VisibilityFor(reading);
        NoteInput.Visibility = VisibilityFor(!reading);
        if (reading) RenderMarkdown(NoteInput.Text);
    }

    private void NoteChanged(object sender, TextChangedEventArgs args)
    {
        if (!ready || fillingNote || selectedNode is null) return;
        noteGeneration++;
        if (selectedNode == draft)
        {
            pendingDraftNote = NoteInput.Text;
            draftDirty = true;
        }
        noteTimer.Stop();
        noteTimer.Start();
    }

    private async void NoteLostFocus(object sender, RoutedEventArgs args)
    {
        if (ready && !fillingNote) await Guard(FlushAsync);
    }

    internal async Task FlushAsync()
    {
        noteTimer?.Stop();
        if (selectedNode is null)
            return;
        var node = selectedNode;
        string note = NoteInput.Text;
        int version = noteGeneration;
        await noteWrite.WaitAsync();
        try
        {
            if (node.Draft)
            {
                if (!draftDirty || persistedDraftNote == pendingDraftNote && persistedDraftPath == pendingDraftPath)
                    return;
                string text = pendingDraftNote, path = pendingDraftPath;
                await core.PostAsync("/api/desktop/draft", new { note = text, path });
                persistedDraftNote = text;
                persistedDraftPath = path;
            }
            else if (node.Note != note)
            {
                var response = await core.PostAsync("/api/draft/timeline/note", new { id = node.Id, note });
                node.Update(response);
                if (!closed && ReferenceEquals(selectedNode, node) && version == noteGeneration && ReadNoteButton.IsChecked == true)
                    RenderMarkdown(note);
            }
        }
        finally { noteWrite.Release(); }
    }

    private async Task ReadDraftAsync()
    {
        if (persistedDraftNote != "" || persistedDraftPath is not null)
            return;
        var value = await core.GetAsync("/api/desktop/draft");
        if (closed || draftDirty) return;
        persistedDraftNote = pendingDraftNote = value.Text("note") ?? "";
        pendingDraftPath = value.Text("path");
        if (pendingDraftPath is not null && !File.Exists(pendingDraftPath))
            pendingDraftPath = null;
        persistedDraftPath = pendingDraftPath;
        await ShowNodeAsync(draft);
    }

    private async void SaveTimelineNode(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        SaveNodeButton.IsEnabled = false;
        try
        {
            var note = NoteInput.Text;
            var path = pendingDraftPath;
            var bytes = pendingImageBytes;
            JsonElement value;
            if (bytes is not null)
                value = await Task.Run(() => core.Upload("/api/draft/import?name=" + pendingImageName.Esc(), pendingImageMime, bytes, note));
            else if (path is not null)
                value = await core.PostAsync("/api/draft/import", new { path, note });
            else
                value = await core.PostAsync("/api/draft/timeline/create", new { note });

            pendingDraftNote = "";
            pendingDraftPath = null;
            pendingImageBytes = null;
            fillingNote = true;
            NoteInput.Text = "";
            fillingNote = false;
            draftDirty = true;
            await FlushAsync();
            await LoadTimelineAsync(false, refresh: true);
            ActivateRow(value);
            Notify("已保存");
        }
        finally { SaveNodeButton.IsEnabled = true; }
    });

    private void ActivateRow(JsonElement value)
    {
        var row = timeline.FirstOrDefault(x => x.Id == value.Text("id"));
        if (row is null && TimelineSearch.Text.Length == 0 && tagFilter is null && noteFilter is null && unreadFilter is null)
        {
            row = new TimelineRow(value);
            timeline.Insert(1, row);
        }
        TimelineList.SelectedItem = row ?? draft;
    }

    private string[] CopySelection() => BatchMode.IsChecked == true ? selectedIds.ToArray() :
        selectedNode == draft ? Array.Empty<string>() : new[] { selectedNode.Id };

    private async void CopyNodes(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var ids = CopySelection();
        await FlushAsync();
        await core.PostAsync("/api/draft/timeline/copy", new { ids });
        await LoadTimelineAsync(false, refresh: true);
        Notify("已添加到剪贴板");
    });

    private async void ExportNodes(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var ids = CopySelection();
        await FlushAsync();
        var output = await SavePickerAsync("Focus Time 截图时间轴", "HTML 文档", ".html");
        if (output is null) return;
        var html = await core.PostTextAsync("/api/draft/timeline/export", new { ids });
        await FileIO.WriteTextAsync(output, html);
        Notify("已导出离线 HTML");
    });

    private async void DeleteNode(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var node = selectedNode;
        if (node.Draft || await Dialog($"删除记录 #{node.Sequence}？",
                new TextBlock { Text = "将删除这条记录的备注与受管图片。" }, "删除").ShowAsync() != ContentDialogResult.Primary)
            return;
        await FlushAsync();
        await core.PostAsync("/api/draft/timeline/delete", new { id = node.Id });
        selectedNode = draft;
        timeline.Remove(node);
        TimelineList.SelectedItem = draft;
        await ShowNodeAsync(draft);
    });

    private void NewCapture(object sender, RoutedEventArgs args) => desktop.StartCapture();

    private async void EditNodeImage(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var node = selectedNode;
        await FlushAsync();
        var query = $"?id={node.Id.Esc()}&v={node.Version.Esc()}";
        var info = await core.GetAsync("/api/draft/timeline/editor" + query);
        var data = Convert.FromBase64String((await core.GetAsync("/api/desktop/image-base" + query)).GetString());
        var result = await desktop.EditAsync(node.Id, node.Version, data, info.Field("marks"));
        if (result is { } saved)
        {
            node.Update(saved);
            await ShowNodeAsync(node);
            Notify("已保存标注");
        }
    });

    private async void ChooseNodeImage(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var file = await OpenPicker(".png", ".jpg", ".jpeg", ".gif", ".bmp").PickSingleFileAsync();
        if (file is not null) await AttachPathAsync(file.Path);
    });

    private async Task AttachPathAsync(string path)
    {
        var node = selectedNode;
        if (node.Draft)
        {
            pendingImageBytes = null;
            pendingDraftPath = path;
            draftDirty = true;
            await FlushAsync();
        }
        else
        {
            await FlushAsync();
            var value = await core.PostAsync("/api/draft/import?id=" + node.Id.Esc(), new { path });
            node.Update(value);
        }
        await ShowNodeAsync(node, changeMode: false);
    }

    private async void RemoveDraftImage(object sender, RoutedEventArgs args)
    {
        pendingDraftPath = null;
        pendingImageBytes = null;
        draftDirty = true;
        await Guard(async () => { await FlushAsync(); await ShowNodeAsync(draft); });
    }

    private static bool IsImageTransfer(DataPackageView data) => data.Contains(StandardDataFormats.Bitmap) || data.Contains(StandardDataFormats.StorageItems);
    private void TimelineDragOver(object sender, DragEventArgs args)
    {
        if (IsImageTransfer(args.DataView)) args.AcceptedOperation = DataPackageOperation.Copy;
    }

    private async void TimelineDrop(object sender, DragEventArgs args)
    {
        var deferred = args.GetDeferral();
        try { await Guard(() => ReceiveImage(args.DataView)); }
        finally { deferred.Complete(); }
    }

    private async void TimelineKeyDown(object sender, KeyRoutedEventArgs args)
    {
        if (args.Key != VirtualKey.V ||
            (InputKeyboardSource.GetKeyStateForCurrentThread(VirtualKey.Control) & Windows.UI.Core.CoreVirtualKeyStates.Down) == 0)
            return;
        var view = Clipboard.GetContent();
        args.Handled = true;
        await Guard(() => ReceiveImage(view));
    }

    private async Task ReceiveImage(DataPackageView view)
    {
        if (view.Contains(StandardDataFormats.StorageItems))
        {
            var file = (await view.GetStorageItemsAsync()).OfType<StorageFile>().FirstOrDefault();
            if (file is not null) { await AttachPathAsync(file.Path); return; }
        }
        if (view.Contains(StandardDataFormats.Bitmap))
        {
            using var stream = await (await view.GetBitmapAsync()).OpenReadAsync();
            if (stream.Size > 24 * 1024 * 1024) throw new ArgumentException("单张图片不能超过 24 MiB");
            using var reader = new DataReader(stream);
            await reader.LoadAsync((uint)stream.Size);
            byte[] bytes = new byte[(int)stream.Size];
            reader.ReadBytes(bytes);
            var node = selectedNode;
            var name = "剪贴板";
            var mime = stream.ContentType;
            if (mime is not ("image/png" or "image/jpeg" or "image/gif" or "image/bmp"))
            {
                using var input = new MemoryStream(bytes);
                using var image = System.Drawing.Image.FromStream(input);
                bytes = FocusTimeDraft.DesktopImage.PngBytes(image);
                mime = "image/png";
            }
            if (node.Draft)
            {
                pendingImageBytes = bytes;
                pendingImageMime = mime;
                pendingImageName = name + (mime == "image/jpeg" ? ".jpg" : "." + mime[6..]);
                pendingDraftPath = null;
                draftDirty = true;
                await FlushAsync();
            }
            else
            {
                await FlushAsync();
                node.Update(await Task.Run(() => core.Upload("/api/draft/import?id=" + node.Id.Esc() + "&name=" + name.Esc(), mime, bytes)));
            }
            await ShowNodeAsync(node, changeMode: false);
        }
        else if (view.Contains(StandardDataFormats.Text))
        {
            string path = (await view.GetTextAsync()).Trim().Trim('"');
            await AttachPathAsync(path);
        }
    }

    private async void ZoomImage(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        if (DetailImage.Source is null) return;
        var image = new Image { Source = DetailImage.Source, MaxHeight = 720, Stretch = Stretch.Uniform };
        var dialog = Dialog("查看图片", image, null);
        await dialog.ShowAsync();
    });

    private void ResizeImage(object sender, DragDeltaEventArgs args) => SetImageHeight(DetailImage.Height + args.VerticalChange);
    private void ResizeImageByKey(object sender, KeyRoutedEventArgs args)
    {
        if (args.Key is not (VirtualKey.Up or VirtualKey.Down)) return;
        SetImageHeight(DetailImage.Height + (args.Key == VirtualKey.Up ? -12 : 12));
        args.Handled = true;
    }
    private void SetImageHeight(double value) => DetailImage.Height = Math.Clamp(value, 100, Math.Max(100, DetailContent.ActualHeight - 200));

    private async void ThumbnailLoaded(object sender, RoutedEventArgs args) => await UpdateThumbnailAsync((Image)sender);
    private async void ThumbnailContextChanged(FrameworkElement sender, DataContextChangedEventArgs args) =>
        await UpdateThumbnailAsync((Image)sender);
    private void ThumbnailUnloaded(object sender, RoutedEventArgs args) => ((Image)sender).Source = null;

    private static async Task UpdateThumbnailAsync(Image image)
    {
        image.Source = null;
        if (!image.IsLoaded || image.DataContext is not TimelineRow { Path: { } path } row)
            return;
        try
        {
            var bitmap = await LoadBitmapAsync(path, 144);
            if (image.IsLoaded && ReferenceEquals(image.DataContext, row) && row.Path == path)
                image.Source = bitmap;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or System.Runtime.InteropServices.COMException)
        {
            if (image.DataContext == row) ToolTipService.SetToolTip(image, "无法读取缩略图");
        }
    }

    private static async Task<BitmapImage> LoadBitmapAsync(string path, int width)
    {
        var file = await StorageFile.GetFileFromPathAsync(path);
        using var stream = await file.OpenReadAsync();
        var image = new BitmapImage { DecodePixelWidth = width };
        await image.SetSourceAsync(stream);
        return image;
    }

    private static async Task<BitmapImage> LoadBitmapAsync(byte[] bytes)
    {
        using var stream = new InMemoryRandomAccessStream();
        using (var writer = new DataWriter(stream))
        {
            writer.WriteBytes(bytes);
            await writer.StoreAsync();
            writer.DetachStream();
        }
        stream.Seek(0);
        var image = new BitmapImage { DecodePixelWidth = 1350 };
        await image.SetSourceAsync(stream);
        return image;
    }

    private ContentDialog Dialog(string title, object content, string primary) => new()
    {
        XamlRoot = Root.XamlRoot, Title = title, Content = content, PrimaryButtonText = primary ?? "",
        CloseButtonText = primary is null ? "关闭" : "取消", DefaultButton = ContentDialogButton.Primary
    };

    private static CalendarDatePicker DateControl(DateTimeOffset? date) => new()
    {
        Date = date, MaxDate = new DateTimeOffset(Data.BeijingNow.Date, TimeSpan.Zero),
        DateFormat = "{year.full}-{month.integer(2)}-{day.integer(2)}"
    };
}
