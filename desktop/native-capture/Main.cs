using System;
using System.IO;
using System.Runtime.InteropServices;
using FocusTimeDraft;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            if (args.Length != 0)
            {
                int result = SetCurrentProcessExplicitAppUserModelID(args[0]);
                if (result < 0)
                    Console.Error.WriteLine("Cannot set the capture taskbar application ID: 0x{0:X8}", result);
            }
            DesktopHost.Run(false, null, 0, 0, null, null, null, true);
            return 0;
        }
        catch (Exception error)
        {
            using (var output = new StreamWriter(Console.OpenStandardError()))
                output.WriteLine(error.Message);
            return 1;
        }
    }

    [DllImport("shell32.dll", ExactSpelling = true, CharSet = CharSet.Unicode)]
    private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);
}
