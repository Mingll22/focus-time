using System;
using System.Globalization;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace FocusTime.WinUI;

public sealed partial class MainWindow
{
    private static Windows.UI.Color ParseColor(string value)
    {
        if (value is { Length: 7 } && value[0] == '#' &&
            uint.TryParse(value.AsSpan(1), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out var rgb))
            return Windows.UI.Color.FromArgb(255, (byte)(rgb >> 16), (byte)(rgb >> 8), (byte)rgb);
        return Microsoft.UI.Colors.Gray;
    }

    private static Border TagChip(Tag tag) => new()
    {
        Background = tag.Background,
        CornerRadius = new CornerRadius(6),
        Padding = new Thickness(7, 3, 7, 3),
        VerticalAlignment = VerticalAlignment.Center,
        Child = new TextBlock { Text = tag.Name, Foreground = tag.Foreground, FontSize = 12, TextTrimming = TextTrimming.CharacterEllipsis }
    };

    private async Task<Tag[]> ReadTagsAsync() =>
        (await core.GetAsync("/api/draft/tags")).Field("items").As<Tag[]>().Reverse().ToArray();

    private async void EditNodeTags(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var node = selectedNode;
        if (node.Draft) return;
        var tags = await ReadTagsAsync();
        var existing = new ListView { ItemsSource = tags, SelectionMode = ListViewSelectionMode.Multiple, MaxHeight = 320 };
        foreach (var item in tags.Where(x => node.Tags.Any(current => x.Id == current.Id)))
            existing.SelectedItems.Add(item);
        var name = new TextBox { Header = "新标签", PlaceholderText = "输入名称可新建并关联", MaxLength = 64 };
        var panel = new StackPanel { Spacing = 8 };
        panel.Children.Add(name);
        panel.Children.Add(existing);
        if (await Dialog($"记录 #{node.Sequence} 的标签", panel, "保存").ShowAsync() != ContentDialogResult.Primary)
            return;
        var selected = existing.SelectedItems.Cast<Tag>().Select(x => x.Id).ToArray();
        await FlushAsync();
        node.Update(await core.PostAsync("/api/draft/timeline/tags", new { id = node.Id, tag_ids = selected, new_tag_name = name.Text }));
        await ShowNodeAsync(node, resetImage: false, changeMode: false);
    });

    private async void ManageTags(object sender, RoutedEventArgs args) => await Guard(async () =>
    {
        var result = await core.GetAsync("/api/draft/tags");
        var tags = result.Field("items").As<Tag[]>().Reverse().ToArray();
        var quick = result.Field("palette").As<string[]>();
        var query = new TextBox { PlaceholderText = "搜索标签" };
        var existing = new ComboBox { ItemsSource = tags, PlaceholderText = "选择已有标签", HorizontalAlignment = HorizontalAlignment.Stretch };
        var name = new TextBox { Header = "标签名称", MaxLength = 64 };
        var color = new ColorPicker
        {
            IsAlphaEnabled = false, IsColorChannelTextInputVisible = true,
            IsHexInputVisible = true, IsMoreButtonVisible = false
        };
        var swatches = new VariableSizedWrapGrid { MaximumRowsOrColumns = 8, Orientation = Orientation.Horizontal };
        foreach (string value in quick)
        {
            var swatch = new Button
            {
                Background = new Microsoft.UI.Xaml.Media.SolidColorBrush(ParseColor(value)),
                Width = 27, Height = 26, MinWidth = 0, MinHeight = 0, Margin = new Thickness(1)
            };
            ToolTipService.SetToolTip(swatch, value);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(swatch, value);
            swatch.Click += (_, _) => color.Color = ParseColor(value);
            swatches.Children.Add(swatch);
        }
        bool changedColor = false;
        color.ColorChanged += (_, _) => changedColor = true;
        existing.SelectionChanged += (_, _) =>
        {
            if (existing.SelectedItem is Tag current)
            {
                name.Text = current.Name;
                color.Color = ParseColor(current.Color);
            }
            changedColor = false;
        };
        query.TextChanged += (_, _) => existing.ItemsSource = tags.Where(x =>
            x.Name.Contains(query.Text.Trim(), StringComparison.CurrentCultureIgnoreCase)).ToArray();
        var form = new StackPanel { Spacing = 8 };
        form.Children.Add(query);
        form.Children.Add(existing);
        form.Children.Add(name);
        form.Children.Add(swatches);
        form.Children.Add(color);
        var dialog = Dialog("管理标签", new ScrollViewer { Content = form, MaxHeight = 480 }, "应用");
        dialog.SecondaryButtonText = "删除所选标签";
        var selection = await dialog.ShowAsync();
        var chosen = existing.SelectedItem as Tag;
        if (selection == ContentDialogResult.Primary)
        {
            var rgb = color.Color;
            string hex = $"#{rgb.R:X2}{rgb.G:X2}{rgb.B:X2}";
            await core.PostAsync("/api/draft/tags", new { id = chosen?.Id, name = name.Text, color = changedColor ? hex : null });
        }
        else if (selection == ContentDialogResult.Secondary && chosen is not null)
        {
            var confirmation = Dialog($"删除标签「{chosen.Name}」？", new TextBlock { Text = "截图与备注保留。" }, "删除");
            if (await confirmation.ShowAsync() == ContentDialogResult.Primary)
                await core.PostAsync("/api/draft/tags/delete", new { id = chosen.Id });
        }
        else return;
        await LoadTimelineAsync(false, refresh: true);
        if (selectedNode != draft) await ShowNodeAsync(selectedNode, resetImage: false, changeMode: false);
    });
}
