using System;
using System.Diagnostics;
using System.Linq;
using Markdig;
using Markdig.Syntax;
using Markdig.Syntax.Inlines;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;

namespace FocusTime.WinUI;

public sealed partial class MainWindow
{
    private static readonly MarkdownPipeline Markdown = new MarkdownPipelineBuilder().DisableHtml().Build();

    private void RenderMarkdown(string text)
    {
        MarkdownBlocks.Children.Clear();
        OutlineItems.Children.Clear();
        if (string.IsNullOrWhiteSpace(text))
        {
            MarkdownBlocks.Children.Add(new TextBlock { Text = "无备注", Foreground = ResourceBrush("MutedBrush") });
            OutlinePane.Visibility = Visibility.Collapsed;
            return;
        }
        var document = Markdig.Markdown.Parse(text, Markdown);
        AddMarkdown(document, MarkdownBlocks, 0);
        OutlinePane.Visibility = VisibilityFor(OutlineItems.Children.Count > 0);
    }

    private void AddMarkdown(ContainerBlock container, StackPanel output, int indent)
    {
        foreach (var block in container)
        {
            if (block is ListBlock list)
            {
                int number = list.IsOrdered && int.TryParse(list.OrderedStart, out var start) ? start : 1;
                foreach (var item in list.OfType<ListItemBlock>())
                {
                    var group = new StackPanel { Spacing = 5, Margin = new Thickness(indent, 0, 0, 0) };
                    var line = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 7 };
                    line.Children.Add(new TextBlock { Text = list.IsOrdered ? $"{number++}." : "•" });
                    var contents = new StackPanel { Spacing = 4, MaxWidth = Math.Max(200, NoteReader.ActualWidth - 44) };
                    AddMarkdown(item, contents, 0);
                    line.Children.Add(contents);
                    group.Children.Add(line);
                    output.Children.Add(group);
                }
                continue;
            }
            if (block is QuoteBlock quote)
            {
                var contents = new StackPanel { Spacing = 6 };
                AddMarkdown(quote, contents, 0);
                output.Children.Add(new Border { BorderThickness = new Thickness(3, 0, 0, 0),
                    BorderBrush = ResourceBrush("TrackBrush"), Padding = new Thickness(12, 3, 0, 3), Child = contents });
                continue;
            }
            if (block is ThematicBreakBlock)
            {
                output.Children.Add(new Border { Height = 1, Background = ResourceBrush("LineBrush") });
                continue;
            }
            if (block is not LeafBlock leaf) continue;

            var paragraph = new Paragraph();
            var rich = new RichTextBlock { Foreground = ResourceBrush("InkBrush"), TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
            if (block is HeadingBlock heading)
            {
                paragraph.FontSize = heading.Level == 1 ? 23 : heading.Level == 2 ? 19 : 16;
                paragraph.FontWeight = Microsoft.UI.Text.FontWeights.SemiBold;
                var anchor = new Button
                {
                    Content = new TextBlock { Text = InlineText(heading.Inline), TextTrimming = TextTrimming.CharacterEllipsis, MaxWidth = 140 },
                    Padding = new Thickness(5 + (heading.Level - 1) * 4, 3, 4, 3),
                    HorizontalAlignment = HorizontalAlignment.Stretch
                };
                anchor.Click += (_, _) => rich.StartBringIntoView(new BringIntoViewOptions { VerticalAlignmentRatio = 0 });
                OutlineItems.Children.Add(anchor);
            }
            if (leaf is CodeBlock)
            {
                rich.FontFamily = new FontFamily("Consolas");
                paragraph.Inlines.Add(new Run { Text = leaf.Lines.ToString() });
            }
            else AddInlines(leaf.Inline, paragraph.Inlines);
            rich.Blocks.Add(paragraph);
            output.Children.Add(rich);
        }
    }

    private static string InlineText(ContainerInline container) => container is null ? "" : string.Concat(
        container.Select(item => item switch
        {
            LiteralInline text => text.Content.ToString(), CodeInline code => code.Content,
            ContainerInline nested => InlineText(nested), LineBreakInline => " ", _ => ""
        }));

    private static void AddInlines(ContainerInline source, InlineCollection target)
    {
        if (source is null) return;
        foreach (var item in source)
        {
            switch (item)
            {
                case LiteralInline text:
                    target.Add(new Run { Text = text.Content.ToString() });
                    break;
                case CodeInline code:
                    target.Add(new Run { Text = code.Content, FontFamily = new FontFamily("Consolas") });
                    break;
                case LineBreakInline { IsHard: true }:
                    target.Add(new LineBreak());
                    break;
                case LineBreakInline:
                    target.Add(new Run { Text = " " });
                    break;
                case EmphasisInline emphasis:
                    Span span = emphasis.DelimiterCount == 2 ? new Bold() : new Italic();
                    AddInlines(emphasis, span.Inlines);
                    target.Add(span);
                    break;
                case LinkInline link when Uri.TryCreate(link.Url, UriKind.Absolute, out var address) && address.Scheme is "http" or "https":
                    var hyperlink = new Hyperlink();
                    string label = InlineText(link);
                    hyperlink.Inlines.Add(new Run { Text = label.Length == 0 ? address.ToString() : label });
                    hyperlink.NavigateUri = address;
                    target.Add(hyperlink);
                    break;
                case ContainerInline nested:
                    AddInlines(nested, target);
                    break;
                case HtmlInline html:
                    target.Add(new Run { Text = html.Tag });
                    break;
            }
        }
    }

    private void ToggleOutline(object sender, RoutedEventArgs args) =>
        ((FrameworkElement)OutlineItems.Parent).Visibility = VisibilityFor(ShowOutline.IsChecked == true);
}
