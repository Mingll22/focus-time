using System;
using System.IO;
using FocusTimeDraft;

internal static class Program
{
    [STAThread]
    private static int Main()
    {
        try
        {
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
}
