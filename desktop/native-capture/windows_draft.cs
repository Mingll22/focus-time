using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace FocusTimeDraft
{
    internal sealed class DesktopHost : Form
    {
        private readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
        private readonly StreamWriter output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false))
        {
            AutoFlush = true
        };
        private bool capturePending;
        private int captureNumber;
        private SelectionOverlay overlay;
        private Screen confirmationScreen;
        private ClipboardConfirmation clipboardConfirmation;
        private readonly List<PinnedScreenshot> pinned = new List<PinnedScreenshot>();

        internal static void Run()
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
            using (var host = new DesktopHost())
            {
                // Create the hidden window handle on the STA before receiving commands.
                host.CreateHandle();
                host.Send(new { type = "ready" });
                new Thread(host.ReadCommands) { IsBackground = true, Name = "Focus Time commands" }.Start();
                Application.Run();
                if (host.clipboardConfirmation != null)
                    host.clipboardConfirmation.Close();
                foreach (PinnedScreenshot window in host.pinned.ToArray())
                    window.Close();
                host.output.Dispose();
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
                // EOF also arrives when the desktop process exits without its normal cleanup.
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
            if (command.Kind == "prepare")
            {
                // Initialize the editor and GDI surfaces without capturing the screen.
                Rectangle screen = Screen.FromPoint(Cursor.Position).Bounds;
                var sample = new Rectangle(screen.Location, new Size(16, 16));
                using (var bitmap = new Bitmap(sample.Width, sample.Height))
                using (var snapshot = new PreviewSurface(bitmap))
                using (var selection = new SelectionOverlay(sample, snapshot, new List<Rectangle>()))
                    selection.CreateControl();
            }
            else if (command.Kind == "capture" && !capturePending)
            {
                CaptureLanguage.English = command.Language == "en";
                CaptureSelection(command.Pin);
            }
            else if (command.Kind == "capture_tags" && overlay != null && command.RequestId == captureNumber)
                overlay.SetTags(command.Tags, command.Error);
            else if (command.Kind == "create_capture_tag" && overlay != null && command.RequestId == captureNumber)
                overlay.CompleteTagCreation(command.Tag, command.Error);
            else if (command.Kind == "finish_capture")
            {
                capturePending = false;
                Screen screen = confirmationScreen;
                confirmationScreen = null;
                string error = command.Error;
                Send(new { type = "capture_result", error = error });
                if (error != null)
                    ShowWarning(error);
                else if (screen != null)
                {
                    clipboardConfirmation = new ClipboardConfirmation(screen.WorkingArea);
                    clipboardConfirmation.FormClosed += (sender, args) => clipboardConfirmation = null;
                    clipboardConfirmation.Show();
                }
            }
        }

        private void CaptureSelection(bool forcePin)
        {
            capturePending = true;
            try
            {
                if (clipboardConfirmation != null)
                    clipboardConfirmation.Close();
                Rectangle desktop = SystemInformation.VirtualScreen;
                List<Rectangle> windows = DesktopImage.CaptureWindowBounds();
                int requestId = ++captureNumber;
                using (PreviewSurface snapshot = PreviewSurface.CaptureDesktop(desktop))
                using (var selection = new SelectionOverlay(desktop, snapshot, windows,
                    name => CreateSelectionTag(requestId, name)))
                {
                    overlay = selection;
                    Send(new { type = "capture_tags", request_id = requestId });
                    try
                    {
                        if (selection.ShowDialog() != DialogResult.OK)
                        {
                            capturePending = false;
                            Send(new { type = "capture_result" });
                            return;
                        }
                    }
                    finally
                    {
                        overlay = null;
                    }
                    Rectangle selectedArea = selection.Selection;
                    selectedArea.Offset(desktop.Location);
                    CompleteSelection(selection, selectedArea, forcePin);
                }
            }
            catch (Exception failure)
            {
                capturePending = false;
                confirmationScreen = null;
                string error = CaptureLanguage.Text("截图失败。", "Screenshot failed. ") + failure.Message;
                Send(new { type = "capture_result", error = error });
                ShowWarning(error);
            }
        }

        private void CreateSelectionTag(int requestId, string name)
        {
            try
            {
                Send(new { type = "create_capture_tag", request_id = requestId, name = name });
            }
            catch (IOException)
            {
                if (overlay != null && requestId == captureNumber)
                    overlay.CompleteTagCreation(null, "标签服务连接已中断");
            }
        }

        private void CompleteSelection(SelectionOverlay selection, Rectangle area, bool forcePin)
        {
            if (selection.Pin || forcePin)
            {
                ShowPinnedScreenshot(selection.RenderSelection(), area.Location);
                capturePending = false;
                Send(new { type = "capture_pinned" });
                return;
            }

            object[] marks = selection.ExportAnnotations();
            string basePng = null;
            if (marks.Length != 0)
                using (Bitmap source = selection.RenderBaseImage())
                    basePng = Convert.ToBase64String(DesktopImage.PngBytes(source));

            using (Bitmap image = selection.RenderSelection())
            {
                confirmationScreen = Screen.FromRectangle(area);
                Send(new
                {
                    type = "screenshot",
                    png = Convert.ToBase64String(DesktopImage.PngBytes(image)),
                    note = selection.Note,
                    tag_id = selection.TagId,
                    base_png = basePng,
                    marks = marks,
                });
            }
        }

        private void ShowPinnedScreenshot(Bitmap image, Point position)
        {
            PinnedScreenshot window = null;
            try
            {
                window = new PinnedScreenshot(image, position);
                OffsetOverlappingPin(window, Screen.FromPoint(position).WorkingArea);
                window.FormClosed += (sender, args) => pinned.Remove(window);
                pinned.Add(window);
                window.Show();
            }
            catch
            {
                if (window == null)
                    image.Dispose();
                else
                {
                    pinned.Remove(window);
                    window.Dispose();
                }
                throw;
            }
        }

        private void OffsetOverlappingPin(PinnedScreenshot window, Rectangle area)
        {
            const int offset = 24;
            int right = Math.Max(area.Left, area.Right - window.Width);
            int bottom = Math.Max(area.Top, area.Bottom - window.Height);
            int dx = right - window.Left >= window.Left - area.Left ? offset : -offset;
            int dy = bottom - window.Top >= window.Top - area.Top ? offset : -offset;
            while (pinned.Exists(other => other.Location == window.Location))
            {
                var next = new Point(Math.Max(area.Left, Math.Min(right, window.Left + dx)),
                    Math.Max(area.Top, Math.Min(bottom, window.Top + dy)));
                if (next == window.Location)
                    break;
                window.Location = next;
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
        public bool Pin { get; set; }
        public string Language { get; set; }
        public CaptureTag[] Tags { get; set; }
        public CaptureTag Tag { get; set; }
        public string Error { get; set; }
    }

    internal sealed class CaptureTag
    {
        public string Id { get; set; }
        public string Name { get; set; }
        public override string ToString() { return Name; }
    }

    internal static class DesktopImage
    {
        public static List<Rectangle> CaptureWindowBounds()
        {
            var windows = new List<Rectangle>();
            IntPtr shellWindow = GetShellWindow();
            // EnumWindows visits the top-level windows in stacking order before the overlay appears.
            EnumWindows((window, unused) =>
            {
                if (!IsWindowVisible(window) || IsIconic(window) || window == shellWindow)
                    return true;
                var className = new StringBuilder(64);
                GetClassName(window, className, className.Capacity);
                switch (className.ToString())
                {
                    case "Progman":
                    case "WorkerW":
                    case "Shell_TrayWnd":
                    case "Shell_SecondaryTrayWnd":
                        return true;
                }
                int cloaked;
                const int FrameBounds = 9, Cloaked = 14;
                if (DwmGetWindowAttribute(window, Cloaked, out cloaked, sizeof(int)) == 0 && cloaked != 0)
                    return true;
                WindowRectangle rect;
                if (DwmGetWindowAttribute(window, FrameBounds, out rect, Marshal.SizeOf(typeof(WindowRectangle))) != 0
                    && !GetWindowRect(window, out rect))
                    return true;
                if (rect.Right > rect.Left && rect.Bottom > rect.Top)
                    windows.Add(Rectangle.FromLTRB(rect.Left, rect.Top, rect.Right, rect.Bottom));
                return true;
            }, IntPtr.Zero);
            return windows;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct WindowRectangle
        {
            public int Left, Top, Right, Bottom;
        }

        private delegate bool WindowCallback(IntPtr window, IntPtr parameter);
        [DllImport("user32.dll")]
        private static extern bool EnumWindows(WindowCallback callback, IntPtr parameter);
        [DllImport("user32.dll")]
        private static extern bool IsWindowVisible(IntPtr window);
        [DllImport("user32.dll")]
        private static extern bool IsIconic(IntPtr window);
        [DllImport("user32.dll")]
        private static extern IntPtr GetShellWindow();
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int GetClassName(IntPtr window, StringBuilder name, int length);
        [DllImport("user32.dll")]
        private static extern bool GetWindowRect(IntPtr window, out WindowRectangle rectangle);
        [DllImport("dwmapi.dll")]
        private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out WindowRectangle value, int size);
        [DllImport("dwmapi.dll")]
        private static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out int value, int size);

        public static byte[] PngBytes(Image image)
        {
            using (var stream = new MemoryStream())
            {
                image.Save(stream, ImageFormat.Png);
                return stream.ToArray();
            }
        }

    }
}
