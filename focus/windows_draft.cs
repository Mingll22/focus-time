using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Drawing;
using System.Drawing.Imaging;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    public sealed class DesktopHost : Form
    {
        private const int WmHotkey = 0x0312;
        private const uint NoRepeat = 0x4000;
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        private readonly StreamWriter output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))
        {
            AutoFlush = true
        };
        private readonly string hotkeyPath;
        private int activeHotkeyId;
        private string activeHotkey;
        private bool capturePending;
        private SelectionOverlay overlay;

        private DesktopHost(string hotkeyPath)
        {
            this.hotkeyPath = hotkeyPath;
        }

        public static void Run(bool registerHotkey, string hotkey, uint modifiers, uint virtualKey,
            string hotkeyPath)
        {
            try
            {
                if (SetThreadDpiAwarenessContext(new IntPtr(-4)) == IntPtr.Zero)
                    SetThreadDpiAwarenessContext(new IntPtr(-3));
            }
            catch (EntryPointNotFoundException)
            {
                SetProcessDpiAwareness(2);
            }

            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
            using (var host = new DesktopHost(hotkeyPath))
            {
                host.Start(registerHotkey, hotkey, modifiers, virtualKey);
                Application.Run();
                if (host.activeHotkeyId != 0)
                    UnregisterHotKey(host.Handle, host.activeHotkeyId);
                host.output.Dispose();
            }
        }

        private void Start(bool registerHotkey, string hotkey, uint modifiers, uint virtualKey)
        {
            // Create the hidden window handle on the STA before receiving commands.
            CreateHandle();
            string error = null;
            if (registerHotkey)
            {
                try
                {
                    ActivateHotkey(hotkey, modifiers, virtualKey, false);
                }
                catch (Win32Exception failure)
                {
                    error = failure.Message;
                    BeginInvoke(new MethodInvoker(() => ShowWarning(error)));
                }
            }
            Send(new { type = "ready", hotkey_registered = activeHotkeyId != 0, error = error });
            new Thread(ReadCommands) { IsBackground = true, Name = "Focus Time commands" }.Start();
        }

        private void ActivateHotkey(string hotkey, uint modifiers, uint virtualKey, bool persist)
        {
            if (hotkey == activeHotkey)
                return;
            int nextId = activeHotkeyId == 1 ? 2 : 1;
            if (!RegisterHotKey(Handle, nextId, NoRepeat | modifiers, virtualKey))
            {
                int code = Marshal.GetLastWin32Error();
                string reason = code == 1409 ? "组合键已被占用" : new Win32Exception(code).Message;
                throw new Win32Exception(code, "截图快捷键 " + hotkey + " 无法注册。" + reason);
            }
            try
            {
                if (persist)
                    SaveHotkey(hotkey);
            }
            catch
            {
                UnregisterHotKey(Handle, nextId);
                throw;
            }
            if (activeHotkeyId != 0)
                UnregisterHotKey(Handle, activeHotkeyId);
            activeHotkeyId = nextId;
            activeHotkey = hotkey;
        }

        private void SaveHotkey(string hotkey)
        {
            string temporary = Path.Combine(Path.GetDirectoryName(hotkeyPath), Path.GetRandomFileName());
            try
            {
                File.WriteAllText(temporary, hotkey, new UTF8Encoding(false));
                if (File.Exists(hotkeyPath))
                    File.Replace(temporary, hotkeyPath, null);
                else
                    File.Move(temporary, hotkeyPath);
            }
            finally
            {
                if (File.Exists(temporary))
                    File.Delete(temporary);
            }
        }

        private void ReadCommands()
        {
            var serializer = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
            try
            {
                using (var input = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8))
                {
                    string line;
                    while ((line = input.ReadLine()) != null)
                    {
                        Command command = serializer.Deserialize<Command>(line);
                        BeginInvoke(new MethodInvoker(() => HandleCommand(command)));
                    }
                }
            }
            catch (Exception error)
            {
                Console.Error.WriteLine(error);
            }
            finally
            {
                // EOF also arrives when the HTTP process exits without its normal cleanup.
                try
                {
                    BeginInvoke(new MethodInvoker(() =>
                    {
                        if (overlay != null)
                            overlay.Close();
                        Application.ExitThread();
                    }));
                }
                catch (InvalidOperationException)
                {
                    // The desktop message loop is already shutting down.
                }
            }
        }

        private void HandleCommand(Command command)
        {
            if (command.Kind == "copy")
            {
                string error = null;
                try
                {
                    NativeClipboard.Copy(Handle, command.Blocks, command.DeadlineMs);
                }
                catch (Exception failure)
                {
                    error = "写入 Windows 剪贴板失败。" + failure.Message;
                }
                Send(new { type = "copy_result", request_id = command.RequestId, error = error });
            }
            else if (command.Kind == "hotkey")
            {
                string error = null;
                try
                {
                    if (DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() >= command.DeadlineMs)
                        throw new TimeoutException("快捷键设置操作超时");
                    ActivateHotkey(command.Hotkey, command.Modifiers, command.VirtualKey, true);
                }
                catch (Exception failure)
                {
                    error = failure is Win32Exception ? failure.Message : "快捷键设置失败。" + failure.Message;
                }
                Send(new { type = "hotkey_result", request_id = command.RequestId, hotkey = activeHotkey, error = error });
            }
            else if (command.Kind == "finish_capture")
            {
                capturePending = false;
                string error = command.Error;
                if (error == null)
                {
                    try
                    {
                        NativeClipboard.Copy(Handle, new[] { new DraftBlock { Image = command.Image } });
                    }
                    catch (Exception failure)
                    {
                        error = "截图已保存，复制到 Windows 剪贴板失败。" + failure.Message;
                    }
                }
                Send(new { type = "capture_result", error = error });
                if (error != null)
                    ShowWarning(error);
            }
        }

        protected override void WndProc(ref Message message)
        {
            if (message.Msg == WmHotkey && activeHotkeyId != 0 && message.WParam.ToInt32() == activeHotkeyId && !capturePending)
                CaptureSelection();
            base.WndProc(ref message);
        }

        private void CaptureSelection()
        {
            capturePending = true;
            try
            {
                Rectangle desktop = SystemInformation.VirtualScreen;
                using (Bitmap snapshot = DesktopImage.Capture(desktop))
                using (var selection = new SelectionOverlay(desktop, snapshot))
                {
                    overlay = selection;
                    try
                    {
                        if (selection.ShowDialog() != DialogResult.OK)
                        {
                            capturePending = false;
                            return;
                        }
                    }
                    finally
                    {
                        overlay = null;
                    }
                    using (Bitmap cropped = snapshot.Clone(selection.Selection, PixelFormat.Format24bppRgb))
                        Send(new { type = "screenshot", png = Convert.ToBase64String(DesktopImage.PngBytes(cropped)) });
                }
            }
            catch (Exception failure)
            {
                capturePending = false;
                string error = "截图失败。" + failure.Message;
                Send(new { type = "capture_result", error = error });
                ShowWarning(error);
            }
        }

        private void Send(object message)
        {
            output.WriteLine(json.Serialize(message));
        }

        private void ShowWarning(string message)
        {
            // MB_TOPMOST | MB_SETFOREGROUND | MB_ICONWARNING
            MessageBox(Handle, message, "Focus Time", 0x00050030);
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);
        [DllImport("user32.dll")]
        private static extern bool UnregisterHotKey(IntPtr window, int id);
        [DllImport("user32.dll")]
        private static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
        [DllImport("shcore.dll")]
        private static extern int SetProcessDpiAwareness(int awareness);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBox(IntPtr window, string text, string caption, uint flags);
    }

    internal sealed class Command
    {
        public string Kind { get; set; }
        public int RequestId { get; set; }
        public long DeadlineMs { get; set; }
        public string Hotkey { get; set; }
        public uint Modifiers { get; set; }
        public uint VirtualKey { get; set; }
        public DraftBlock[] Blocks { get; set; }
        public DraftImage Image { get; set; }
        public string Error { get; set; }
    }

    internal sealed class DraftBlock
    {
        public string Text { get; set; }
        public DraftImage Image { get; set; }
    }

    internal sealed class DraftImage
    {
        public string WindowsPath { get; set; }
        public string Path { get; set; }
    }

    internal static class DesktopImage
    {
        public static Bitmap Capture(Rectangle desktop)
        {
            var snapshot = new Bitmap(desktop.Width, desktop.Height, PixelFormat.Format24bppRgb);
            try
            {
                IntPtr screen = GetDC(IntPtr.Zero);
                if (screen == IntPtr.Zero)
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                try
                {
                    using (Graphics destination = Graphics.FromImage(snapshot))
                    {
                        IntPtr hdc = destination.GetHdc();
                        try
                        {
                            // SRCCOPY | CAPTUREBLT includes layered desktop windows.
                            if (!BitBlt(hdc, 0, 0, desktop.Width, desktop.Height, screen, desktop.X, desktop.Y, 0x40CC0020))
                                throw new Win32Exception(Marshal.GetLastWin32Error());
                        }
                        finally
                        {
                            destination.ReleaseHdc(hdc);
                        }
                    }
                }
                finally
                {
                    ReleaseDC(IntPtr.Zero, screen);
                }
                return snapshot;
            }
            catch
            {
                snapshot.Dispose();
                throw;
            }
        }

        public static byte[] PngBytes(Image image)
        {
            using (var stream = new MemoryStream())
            {
                image.Save(stream, ImageFormat.Png);
                return stream.ToArray();
            }
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern IntPtr GetDC(IntPtr window);
        [DllImport("user32.dll")]
        private static extern int ReleaseDC(IntPtr window, IntPtr context);
        [DllImport("gdi32.dll", SetLastError = true)]
        private static extern bool BitBlt(IntPtr destination, int x, int y, int width, int height,
            IntPtr source, int sourceX, int sourceY, uint rasterOperation);
    }

    internal sealed class SelectionOverlay : Form
    {
        private readonly Bitmap snapshot;
        private readonly Rectangle hintMonitor;
        private readonly Font hintFont = new Font("Microsoft YaHei UI", 11);
        private Point start;
        private bool dragging;
        public Rectangle Selection { get; private set; }

        public SelectionOverlay(Rectangle desktop, Bitmap snapshot)
        {
            this.snapshot = snapshot;
            hintMonitor = Screen.FromPoint(Cursor.Position).Bounds;
            hintMonitor.Offset(-desktop.Left, -desktop.Top);
            Text = "Focus Time 截图";
            AccessibleName = "截图选区";
            StartPosition = FormStartPosition.Manual;
            FormBorderStyle = FormBorderStyle.None;
            AutoScaleMode = AutoScaleMode.None;
            ShowInTaskbar = false;
            TopMost = true;
            Cursor = Cursors.Cross;
            Bounds = desktop;
            SetStyle(ControlStyles.Opaque | ControlStyles.OptimizedDoubleBuffer |
                     ControlStyles.StandardClick | ControlStyles.StandardDoubleClick, true);
        }

        protected override void OnShown(EventArgs args)
        {
            base.OnShown(args);
            Activate();
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            Graphics graphics = args.Graphics;
            graphics.DrawImageUnscaled(snapshot, 0, 0);
            var state = graphics.Save();
            if (!Selection.IsEmpty)
                graphics.ExcludeClip(Selection);
            using (var shade = new SolidBrush(Color.FromArgb(128, 25, 33, 30)))
                graphics.FillRectangle(shade, ClientRectangle);
            graphics.Restore(state);

            if (!Selection.IsEmpty)
            {
                using (var border = new Pen(Color.FromArgb(160, 217, 184), 2))
                    graphics.DrawRectangle(border, Selection.Left, Selection.Top, Selection.Width - 1, Selection.Height - 1);
            }

            string hint = Selection.IsEmpty ? "拖拽框选区域    Esc 取消" : "Enter 或双击确认    Esc 取消";
            Size label = TextRenderer.MeasureText(graphics, hint, hintFont);
            var badge = new Rectangle(hintMonitor.Left + (hintMonitor.Width - label.Width - 32) / 2,
                hintMonitor.Top + 18, label.Width + 32, label.Height + 14);
            using (var background = new SolidBrush(Color.FromArgb(34, 45, 39)))
                graphics.FillRectangle(background, badge);
            TextRenderer.DrawText(graphics, hint, hintFont, badge, Color.FromArgb(231, 237, 232),
                TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
        }

        protected override void OnMouseDown(MouseEventArgs args)
        {
            base.OnMouseDown(args);
            if (args.Button != MouseButtons.Left)
                return;
            dragging = true;
            start = Clamp(args.Location);
            Capture = true;
        }

        protected override void OnMouseMove(MouseEventArgs args)
        {
            base.OnMouseMove(args);
            if (dragging)
                DragTo(args.Location);
        }

        protected override void OnMouseUp(MouseEventArgs args)
        {
            base.OnMouseUp(args);
            if (args.Button != MouseButtons.Left || !dragging)
                return;
            DragTo(args.Location);
            dragging = false;
            Capture = false;
        }

        protected override void OnMouseDoubleClick(MouseEventArgs args)
        {
            base.OnMouseDoubleClick(args);
            if (args.Button == MouseButtons.Left && Selection.Contains(args.Location))
                Confirm();
        }

        protected override bool ProcessCmdKey(ref Message message, Keys keyData)
        {
            if (keyData == Keys.Enter)
            {
                if (!dragging)
                    Confirm();
                return true;
            }
            if (keyData == Keys.Escape)
            {
                DialogResult = DialogResult.Cancel;
                return true;
            }
            return base.ProcessCmdKey(ref message, keyData);
        }

        private Point Clamp(Point point)
        {
            return new Point(Math.Max(0, Math.Min(point.X, snapshot.Width - 1)),
                Math.Max(0, Math.Min(point.Y, snapshot.Height - 1)));
        }

        private void DragTo(Point location)
        {
            Point end = Clamp(location);
            if (start == end)
                return;
            int left = Math.Min(start.X, end.X);
            int top = Math.Min(start.Y, end.Y);
            Selection = Rectangle.FromLTRB(left, top,
                Math.Max(left + 1, Math.Max(start.X, end.X)), Math.Max(top + 1, Math.Max(start.Y, end.Y)));
            Invalidate();
        }

        private void Confirm()
        {
            if (!Selection.IsEmpty)
                DialogResult = DialogResult.OK;
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
                hintFont.Dispose();
            base.Dispose(disposing);
        }
    }

    internal static class NativeClipboard
    {
        private const uint Dib = 8;
        private const uint UnicodeText = 13;
        private const uint FileDrop = 15;
        private const int MaxEmbeddedBytes = 32 * 1024 * 1024;
        private const string RtfHeader = @"{\rtf1\ansi\uc1\deff0{\fonttbl{\f0 Arial;}}\f0\fs22 ";

        private sealed class Item : IDisposable
        {
            public readonly uint Format;
            public IntPtr Handle;

            public Item(uint format, byte[] bytes)
            {
                Format = format;
                // GMEM_MOVEABLE; ownership passes to the OS after SetClipboardData.
                Handle = GlobalAlloc(0x0002, (UIntPtr)bytes.Length);
                if (Handle == IntPtr.Zero)
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                try
                {
                    IntPtr destination = GlobalLock(Handle);
                    if (destination == IntPtr.Zero)
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                    try
                    {
                        Marshal.Copy(bytes, 0, destination, bytes.Length);
                    }
                    finally
                    {
                        GlobalUnlock(Handle);
                    }
                }
                catch
                {
                    Dispose();
                    throw;
                }
            }

            public void Dispose()
            {
                if (Handle != IntPtr.Zero)
                {
                    GlobalFree(Handle);
                    Handle = IntPtr.Zero;
                }
            }
        }

        public static void Copy(IntPtr owner, DraftBlock[] blocks, long deadlineMs = long.MaxValue)
        {
            CheckDeadline(deadlineMs);
            var entries = new List<Item>();
            try
            {
                if (blocks.Length == 1 && blocks[0].Image != null)
                    BuildSingle(blocks[0].Image, entries);
                else
                    BuildSequence(blocks, entries, deadlineMs);
                Publish(owner, entries, deadlineMs);
            }
            finally
            {
                foreach (Item entry in entries)
                    entry.Dispose();
            }
        }

        private static void BuildSingle(DraftImage reference, List<Item> entries)
        {
            using (Image image = Image.FromFile(reference.WindowsPath))
            {
                bool jpeg = image.RawFormat.Guid == ImageFormat.Jpeg.Guid;
                byte[] png = image.RawFormat.Guid == ImageFormat.Png.Guid
                    ? File.ReadAllBytes(reference.WindowsPath)
                    : DesktopImage.PngBytes(image);
                byte[] richImage = jpeg ? File.ReadAllBytes(reference.WindowsPath) : png;
                var html = new StringBuilder();
                var rtf = new StringBuilder(RtfHeader);
                int embeddedBytes = 0;
                AppendRichImage(image.Size, richImage, jpeg, html, rtf, ref embeddedBytes);
                AddRichFormats(html, rtf, entries);
                entries.Add(new Item(Register("PNG"), png));
                entries.Add(new Item(Dib, DibBytes(image)));
            }
            AddFiles(new[] { reference.WindowsPath }, entries);
            entries.Add(new Item(UnicodeText, Encoding.Unicode.GetBytes(reference.Path + '\0')));
        }

        private static void BuildSequence(DraftBlock[] blocks, List<Item> entries, long deadlineMs)
        {
            var html = new StringBuilder("<div style=\"white-space: pre-wrap\">");
            var rtf = new StringBuilder(RtfHeader);
            var text = new StringBuilder();
            bool previousWasImage = false;
            int embeddedBytes = 0;
            foreach (DraftBlock block in blocks)
            {
                CheckDeadline(deadlineMs);
                bool isImage = block.Image != null;
                string content = isImage ? block.Image.Path : block.Text.Replace("\r\n", "\n").Replace('\r', '\n');
                if ((isImage || previousWasImage) && text.Length > 0 && text[text.Length - 1] != '\n' &&
                    !content.StartsWith("\n", StringComparison.Ordinal))
                {
                    text.Append('\n');
                    html.Append("<br>");
                    rtf.Append(@"\par ");
                }
                text.Append(content);
                previousWasImage = isImage;
                if (isImage)
                {
                    DraftImage reference = block.Image;
                    using (Image image = Image.FromFile(reference.WindowsPath))
                    {
                        bool jpeg = image.RawFormat.Guid == ImageFormat.Jpeg.Guid;
                        byte[] encoded = jpeg || image.RawFormat.Guid == ImageFormat.Png.Guid
                            ? File.ReadAllBytes(reference.WindowsPath)
                            : DesktopImage.PngBytes(image);
                        AppendRichImage(image.Size, encoded, jpeg, html, rtf, ref embeddedBytes);
                    }
                }
                else
                {
                    html.Append(WebUtility.HtmlEncode(content).Replace("\n", "<br>"));
                    AppendRtfText(rtf, content);
                }
            }
            AddRichFormats(html.Append("</div>"), rtf, entries);
            // Chromium exposes only Files when CF_HDROP coexists with text or HTML.
            // Keep mixed clipboard selections readable when pasted back in the editor.
            entries.Add(new Item(UnicodeText, Encoding.Unicode.GetBytes(text.Replace("\n", "\r\n").Append('\0').ToString())));
        }

        private static void AddRichFormats(StringBuilder html, StringBuilder rtf, List<Item> entries)
        {
            entries.Add(new Item(Register("Rich Text Format"), Encoding.ASCII.GetBytes(rtf.Append('}').Append('\0').ToString())));
            entries.Add(new Item(Register("HTML Format"), HtmlBytes(html.ToString())));
        }

        private static void AppendRichImage(Size size, byte[] encoded, bool jpeg, StringBuilder html,
            StringBuilder rtf, ref int embeddedBytes)
        {
            embeddedBytes += encoded.Length;
            if (embeddedBytes > MaxEmbeddedBytes)
                throw new InvalidOperationException("图文复制的图片数据超过 32 MiB，请分段复制。");

            int width = Math.Min(size.Width, 600);
            int height = Math.Max(1, (int)Math.Round(size.Height * (double)width / size.Width));
            html.AppendFormat(CultureInfo.InvariantCulture,
                "<img alt=\"\" width=\"{0}\" height=\"{1}\" src=\"data:image/{2};base64,{3}\">",
                width, height, jpeg ? "jpeg" : "png", Convert.ToBase64String(encoded));
            rtf.AppendFormat(CultureInfo.InvariantCulture,
                @"{{\pict\{0}\picw{1}\pich{2}\picwgoal{3}\pichgoal{4}",
                jpeg ? "jpegblip" : "pngblip", size.Width, size.Height, width * 15, height * 15);
            const string digits = "0123456789ABCDEF";
            var hex = new char[4096];
            rtf.Append('\n');
            for (int offset = 0; offset < encoded.Length; offset += hex.Length / 2)
            {
                int count = Math.Min(hex.Length / 2, encoded.Length - offset);
                for (int index = 0; index < count; index++)
                {
                    byte value = encoded[offset + index];
                    hex[index * 2] = digits[value >> 4];
                    hex[index * 2 + 1] = digits[value & 15];
                }
                rtf.Append(hex, 0, count * 2);
            }
            rtf.Append('}');
        }

        private static void AppendRtfText(StringBuilder output, string text)
        {
            foreach (char character in text)
            {
                switch (character)
                {
                    case '\\':
                    case '{':
                    case '}':
                        output.Append('\\').Append(character);
                        break;
                    case '\n':
                        output.Append(@"\line ");
                        break;
                    case '\t':
                        output.Append(@"\tab ");
                        break;
                    default:
                        if (character >= ' ' && character <= '~')
                            output.Append(character);
                        else
                            output.AppendFormat(CultureInfo.InvariantCulture, @"\u{0}?", (short)character);
                        break;
                }
            }
        }

        private static byte[] HtmlBytes(string fragment)
        {
            const string header = "Version:1.0\r\nStartHTML:{0:D10}\r\nEndHTML:{1:D10}\r\n" +
                "StartFragment:{2:D10}\r\nEndFragment:{3:D10}\r\n";
            const string open = "<html><body><!--StartFragment-->";
            const string close = "<!--EndFragment--></body></html>";
            Encoding utf8 = Encoding.UTF8;
            int startHtml = utf8.GetByteCount(String.Format(CultureInfo.InvariantCulture, header, 0, 0, 0, 0));
            int startFragment = startHtml + utf8.GetByteCount(open);
            int endFragment = startFragment + utf8.GetByteCount(fragment);
            int endHtml = endFragment + utf8.GetByteCount(close);
            return utf8.GetBytes(String.Format(CultureInfo.InvariantCulture, header, startHtml, endHtml,
                startFragment, endFragment) + open + fragment + close + '\0');
        }

        private static byte[] DibBytes(Image image)
        {
            using (var bitmap = new Bitmap(image.Width, image.Height, PixelFormat.Format24bppRgb))
            using (var stream = new MemoryStream())
            {
                using (var graphics = Graphics.FromImage(bitmap))
                {
                    graphics.Clear(Color.White);
                    graphics.DrawImageUnscaled(image, 0, 0);
                }
                bitmap.Save(stream, ImageFormat.Bmp);
                // CF_DIB is the BMP payload without its 14-byte file header.
                byte[] bytes = stream.ToArray();
                var dib = new byte[bytes.Length - 14];
                Buffer.BlockCopy(bytes, 14, dib, 0, dib.Length);
                return dib;
            }
        }

        private static void AddFiles(IList<string> paths, List<Item> entries)
        {
            byte[] names = Encoding.Unicode.GetBytes(String.Join("\0", paths) + "\0\0");
            var drop = new byte[20 + names.Length];
            drop[0] = 20; // DROPFILES.pFiles
            drop[16] = 1; // DROPFILES.fWide
            Buffer.BlockCopy(names, 0, drop, 20, names.Length);
            entries.Add(new Item(FileDrop, drop));
            entries.Add(new Item(Register("Preferred DropEffect"), BitConverter.GetBytes(1))); // DROPEFFECT_COPY
        }

        private static uint Register(string format)
        {
            uint result = RegisterClipboardFormat(format);
            if (result == 0)
                throw new Win32Exception(Marshal.GetLastWin32Error());
            return result;
        }

        private static void CheckDeadline(long deadlineMs)
        {
            if (DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() >= deadlineMs)
                throw new TimeoutException("剪贴板操作超时，请重新复制或分段复制。");
        }

        private static void Publish(IntPtr owner, List<Item> entries, long deadlineMs)
        {
            for (int attempt = 0; !OpenClipboard(owner); attempt++)
            {
                int lastError = Marshal.GetLastWin32Error();
                CheckDeadline(deadlineMs);
                if (attempt == 9)
                    throw new Win32Exception(lastError);
                Thread.Sleep(40);
            }
            try
            {
                CheckDeadline(deadlineMs);
                if (!EmptyClipboard())
                    throw new Win32Exception(Marshal.GetLastWin32Error());
                foreach (Item item in entries)
                {
                    if (SetClipboardData(item.Format, item.Handle) == IntPtr.Zero)
                        throw new Win32Exception(Marshal.GetLastWin32Error());
                    item.Handle = IntPtr.Zero;
                }
            }
            finally
            {
                CloseClipboard();
            }
        }

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool OpenClipboard(IntPtr window);
        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool EmptyClipboard();
        [DllImport("user32.dll")]
        private static extern bool CloseClipboard();
        [DllImport("user32.dll", SetLastError = true)]
        private static extern IntPtr SetClipboardData(uint format, IntPtr memory);
        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern uint RegisterClipboardFormat(string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr GlobalAlloc(uint flags, UIntPtr bytes);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr GlobalLock(IntPtr memory);
        [DllImport("kernel32.dll")]
        private static extern bool GlobalUnlock(IntPtr memory);
        [DllImport("kernel32.dll")]
        private static extern IntPtr GlobalFree(IntPtr memory);
    }
}
