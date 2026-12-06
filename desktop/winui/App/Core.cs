using System;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

namespace FocusTime.WinUI;

internal sealed class Core : IDisposable
{
    internal static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true
    };

    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate IntPtr NativeRequest(IntPtr text);

    [UnmanagedFunctionPointer(CallingConvention.Winapi)]
    private delegate void NativeFree(IntPtr text);

    // Rust HTTP workers may continue to unwind after a regular exit request.
    private static readonly NativeRequest RequestCallback = Dispatch;
    private static readonly NativeFree FreeCallback = Marshal.FreeCoTaskMem;

    private sealed class Handle : SafeHandleZeroOrMinusOneIsInvalid
    {
        public Handle() : base(true) { }

        protected override bool ReleaseHandle()
        {
            focus_close(handle);
            return true;
        }
    }

    internal sealed record Request(string Method, string Url, string Mime, string Note, string Body, bool Binary);
    private sealed record Response(int Status, string Mime, string Body, bool Binary);
    private readonly Handle handle;

    public string Root { get; }
    public string NetworkError { get; }

    public Core(Options options)
    {
        var config = new
        {
            root = options.Root, import = options.Import, port = options.Port,
            isolated = options.Isolated, no_collection = options.NoCollection
        };
        var result = focus_open(JsonSerializer.Serialize(config, Json), RequestCallback, FreeCallback, out handle);
        try
        {
            var data = Parse(Read(result).Body);
            Root = data.Text("root");
            NetworkError = data.Text("network_error");
        }
        catch
        {
            handle.Dispose();
            throw;
        }
    }

    public JsonElement Get(string url) => Parse(Call(new("GET", url, null, null, null, false)).Body);
    public Task<JsonElement> GetAsync(string url) => Task.Run(() => Get(url));

    public JsonElement Post(string url, object value) =>
        Parse(Call(new("POST", url, "application/json", null, JsonSerializer.Serialize(value, Json), false)).Body);
    public Task<JsonElement> PostAsync(string url, object value) => Task.Run(() => Post(url, value));

    public Task<string> GetTextAsync(string url) =>
        Task.Run(() => Call(new("GET", url, null, null, null, false)).Body);
    public Task<string> PostTextAsync(string url, object value) => Task.Run(() =>
        Call(new("POST", url, "application/json", null, JsonSerializer.Serialize(value, Json), false)).Body);

    public JsonElement Upload(string url, string mime, byte[] data, string note = null) =>
        Parse(Call(new("POST", url, mime, note is null ? null : Uri.EscapeDataString(note),
            Convert.ToBase64String(data), true)).Body);

    public JsonElement SaveImage(object metadata, byte[] png, byte[] original) =>
        Parse(Read(focus_save(handle, JsonSerializer.Serialize(metadata, Json), png, (nuint)png.Length,
            original, (nuint)(original?.Length ?? 0))).Body);

    public static bool Manage(string[] args) =>
        Parse(Read(focus_manage(JsonSerializer.Serialize(args))).Body).GetBoolean();

    private Response Call(Request request) =>
        Read(focus_request(handle, JsonSerializer.Serialize(request, Json)));

    private static JsonElement Parse(string json) => JsonSerializer.Deserialize<JsonElement>(json);

    private static Response Read(IntPtr address)
    {
        if (address == IntPtr.Zero)
            throw new InvalidOperationException("Rust 服务未返回结果");
        try
        {
            var response = JsonSerializer.Deserialize<Response>(Marshal.PtrToStringUTF8(address), Json);
            if (response.Status >= 400)
                throw new InvalidOperationException(Parse(response.Body).Text("error") ?? "请求失败");
            return response;
        }
        finally { focus_free(address); }
    }

    private static IntPtr Dispatch(IntPtr text)
    {
        try
        {
            var request = JsonSerializer.Deserialize<Request>(Marshal.PtrToStringUTF8(text), Json);
            return Marshal.StringToCoTaskMemUTF8(JsonSerializer.Serialize(App.Instance.DesktopRequest(request), Json));
        }
        catch (Exception error)
        {
            return Marshal.StringToCoTaskMemUTF8(JsonSerializer.Serialize(new { error = error.Message }, Json));
        }
    }

    public void Dispose() => handle.Dispose();

    private const string Library = "focus_time_winui.dll";

    [DllImport(Library)]
    private static extern IntPtr focus_open([MarshalAs(UnmanagedType.LPUTF8Str)] string options,
        NativeRequest callback, NativeFree release, out Handle handle);

    [DllImport(Library)]
    private static extern IntPtr focus_request(Handle handle, [MarshalAs(UnmanagedType.LPUTF8Str)] string request);

    [DllImport(Library)]
    private static extern IntPtr focus_save(Handle handle, [MarshalAs(UnmanagedType.LPUTF8Str)] string metadata,
        byte[] png, nuint length, byte[] original, nuint originalLength);

    [DllImport(Library)]
    private static extern IntPtr focus_manage([MarshalAs(UnmanagedType.LPUTF8Str)] string args);

    [DllImport(Library)]
    private static extern void focus_close(IntPtr handle);

    [DllImport(Library)]
    private static extern void focus_free(IntPtr response);
}

internal static class Data
{
    public static JsonElement Field(this JsonElement value, string key) =>
        value.ValueKind == JsonValueKind.Object && value.TryGetProperty(key, out var field) ? field : default;

    public static string Text(this JsonElement value, string key) =>
        value.Field(key) is { ValueKind: JsonValueKind.String } field ? field.GetString() : null;

    public static bool Flag(this JsonElement value, string key) => value.Field(key).ValueKind == JsonValueKind.True;

    public static double Number(this JsonElement value, string key) =>
        value.Field(key) is { ValueKind: JsonValueKind.Number } field ? field.GetDouble() : 0;

    public static T As<T>(this JsonElement value) => value.Deserialize<T>(Core.Json);

    public static DateTime BeijingNow => DateTime.UtcNow.AddHours(8);
    public static DateTime Beijing(double seconds) => DateTime.UnixEpoch.AddSeconds(seconds).AddHours(8);
    public static string DateKey(this DateTime value) => value.ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture);
    public static string Esc(this string value) => Uri.EscapeDataString(value ?? "");
}
