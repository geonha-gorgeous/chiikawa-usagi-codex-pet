// Windows PowerShell 5.1 / .NET Framework. Only the local sprite strip is
// decoded. UI Automation supplies an image rectangle, never desktop pixels.
using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

public static class UsagiQuestion
{
    const int CellW = 192, CellH = 208;
    const int GwlExStyle = -20, Topmost = 8, Transparent = 0x20, NoActivate = 0x08000000, ToolWindow = 0x80;
    static readonly int[] Starts = { 0, 146, 293, 439, 585, 732 };
    delegate bool Visit(IntPtr hwnd, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(Visit visit, IntPtr data);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll", EntryPoint="GetWindowLongW")] static extern int GetStyle(IntPtr hwnd, int index);
    [DllImport("user32.dll", EntryPoint="SetWindowLongW")] static extern int SetStyle(IntPtr hwnd, int index, int style);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr hwnd, IntPtr after, int x, int y, int w, int h, int flags);
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);

    static bool IsPet(Rect r)
    {
        return r.Width >= 32 && r.Width <= 1536 && r.Height > 0 &&
               Math.Abs(r.Width / r.Height - (double)CellW / CellH) < 0.035;
    }

    static AutomationElement Locate()
    {
        AutomationElement result = null;
        EnumWindows(delegate(IntPtr handle, IntPtr unused) {
            if (!IsWindowVisible(handle) || IsIconic(handle) || (GetStyle(handle, GwlExStyle) & Topmost) == 0)
                return true;
            try {
                int pid;
                GetWindowThreadProcessId(handle, out pid);
                using (Process app = Process.GetProcessById(pid)) {
                    string name = app.ProcessName;
                    if (!name.Equals("Codex", StringComparison.OrdinalIgnoreCase) &&
                        !name.Equals("ChatGPT", StringComparison.OrdinalIgnoreCase)) return true;
                }
                AutomationElement window = AutomationElement.FromHandle(handle);
                var images = window.FindAll(TreeScope.Descendants,
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Image));
                foreach (AutomationElement image in images) {
                    var info = image.Current;
                    string title = info.Name ?? "";
                    if (title != "Usagi pet" && title != "Usagi \uD3AB" && title != "Usagi") continue;
                    Rect r = info.BoundingRectangle;
                    if (!info.IsOffscreen && IsPet(r) && window.Current.BoundingRectangle.Contains(r)) {
                        result = image;
                        return false;
                    }
                }
            } catch (Exception) { /* A disappearing window is not a target. */ }
            return true;
        }, IntPtr.Zero);
        return result;
    }

    // Chromium may publish its accessibility tree just after the first query.
    // Never draw at a cached position from a previous notification.
    static AutomationElement LocateWhenReady()
    {
        foreach (int delay in new int[] { 0, 80, 160 }) {
            if (delay > 0) System.Threading.Thread.Sleep(delay);
            var image = Locate();
            if (image != null) return image;
        }
        return null;
    }

    static bool StillPresent(ref AutomationElement pet, Rect rect)
    {
        try {
            var current = pet.Current;
            return !current.IsOffscreen && current.BoundingRectangle == rect;
        } catch (ElementNotAvailableException) {
            // A rerender may replace the accessible image. A moved or hidden
            // image must still stop the replay, including the second cue.
            pet = Locate();
            return pet != null && pet.Current.BoundingRectangle == rect;
        }
    }

    static BitmapSource[] Frames(string path)
    {
        BitmapSource sheet;
        using (var stream = File.OpenRead(path)) {
            sheet = new PngBitmapDecoder(stream, BitmapCreateOptions.PreservePixelFormat,
                                         BitmapCacheOption.OnLoad).Frames[0];
        }
        if (sheet.PixelWidth != 6 * CellW || sheet.PixelHeight != CellH) throw new InvalidDataException();
        var poses = new BitmapSource[6];
        for (int i = 0; i < poses.Length; i++) {
            poses[i] = new CroppedBitmap(sheet, new Int32Rect(i * CellW, 0, CellW, CellH));
            poses[i].Freeze();
        }
        return poses;
    }

    // The warm backdrop covers the native pose without hiding, capturing or
    // changing the original pet window. Input continues to reach that window.
    static Border Art(Image sprite)
    {
        var glow = new RadialGradientBrush(Color.FromRgb(255, 249, 217), Color.FromRgb(252, 228, 165));
        glow.Freeze();
        return new Border { Background = glow, CornerRadius = new CornerRadius(22),
                            Child = sprite, IsHitTestVisible = false };
    }

    static Window CreateHiddenPanel(Rect r, Border art)
    {
        var w = new Window {
            WindowStyle = WindowStyle.None, AllowsTransparency = true, Background = Brushes.Transparent,
            ResizeMode = ResizeMode.NoResize, Focusable = false, ShowActivated = false, ShowInTaskbar = false,
            IsHitTestVisible = false, Topmost = true, Content = art,
            WindowStartupLocation = WindowStartupLocation.Manual,
            Left = r.X, Top = r.Y, Width = r.Width, Height = r.Height
        };
        try {
            var hwnd = new WindowInteropHelper(w).EnsureHandle();
            int mask = NoActivate | Transparent | ToolWindow;
            SetStyle(hwnd, GwlExStyle, GetStyle(hwnd, GwlExStyle) | mask);
            if ((GetStyle(hwnd, GwlExStyle) & mask) != mask) throw new InvalidOperationException();
            // UIA returns physical pixels, including negative monitor origins.
            if (!SetWindowPos(hwnd, new IntPtr(-1), (int)Math.Round(r.X), (int)Math.Round(r.Y),
                              (int)Math.Round(r.Width), (int)Math.Round(r.Height), 0x0010))
                throw new InvalidOperationException();
            return w;
        } catch { w.Close(); throw; }
    }

    public static int FrameAt(int ms)
    {
        if (ms < 0 || ms >= 6000) return -1;
        int col = 0;
        while (col < 5 && ms % 1000 >= Starts[col + 1]) col++;
        return 6 * (ms / 1000) + col;
    }

    static void Emit(string line)
    {
        Console.Out.WriteLine(line);
        Console.Out.Flush();
    }

    // The isolated check renders the same art to memory without opening a
    // window, reading accessibility data or interacting with the desktop.
    public static int Run(string file, bool offscreen)
    {
        IntPtr dpi = IntPtr.Zero;
        Window panel = null;
        var timer = new DispatcherTimer(DispatcherPriority.Render);
        try {
            if (!offscreen) {
                if (!Environment.UserInteractive || !SystemParameters.ClientAreaAnimation) return 3;
                try { dpi = SetThreadDpiAwarenessContext(new IntPtr(-4)); }
                catch (EntryPointNotFoundException) { }
            }
            AutomationElement pet = offscreen ? null : LocateWhenReady();
            if (!offscreen && pet == null) return 3;
            Rect rect = offscreen ? new Rect(0, 0, CellW, CellH) : pet.Current.BoundingRectangle;
            if (!IsPet(rect)) return 3;
            BitmapSource[] poses = Frames(file);
            var sprite = new Image { Source = poses[0], Stretch = Stretch.Fill };
            var art = Art(sprite);
            if (!offscreen) {
                panel = CreateHiddenPanel(rect, art);
                panel.Show();
            }
            var frame = new DispatcherFrame();
            var clock = Stopwatch.StartNew();
            int last = -1, check = 0, status = 0;
            bool repeated = false;
            Action step = delegate {
                try {
                    int now = (int)clock.ElapsedMilliseconds;
                    int position = FrameAt(now);
                    if (position < 0) { frame.Continue = false; return; }
                    if (pet != null && (now >= check || (!repeated && now >= 3000))) {
                        check = now + 90;
                        if (!StillPresent(ref pet, rect) ||
                            !panel.IsVisible || !SystemParameters.ClientAreaAnimation) {
                            Emit("cancel");
                            frame.Continue = false;
                            return;
                        }
                    }
                    if (position != last) {
                        sprite.Source = poses[position % 6];
                        if (offscreen) {
                            art.Measure(rect.Size);
                            art.Arrange(rect);
                            art.UpdateLayout();
                            var bitmap = new RenderTargetBitmap(CellW, CellH, 96, 96, PixelFormats.Pbgra32);
                            bitmap.Render(art);
                            byte[] center = new byte[4];
                            bitmap.CopyPixels(new Int32Rect(96, 120, 1, 1), center, 4, 0);
                            if (center[2] < 180 || center[1] > 170 || center[3] != 255)
                                throw new InvalidDataException();
                            Emit("frame " + position + " " + now);
                        }
                        if (last < 0) Emit("cue 0");
                        last = position;
                    }
                    if (!repeated && now >= 3000) { repeated = true; Emit("cue 1"); }
                } catch { status = 4; frame.Continue = false; }
            };
            timer.Interval = TimeSpan.FromMilliseconds(16);
            timer.Tick += delegate { step(); };
            step();
            if (frame.Continue) {
                timer.Start();
                Dispatcher.PushFrame(frame);
            }
            if (offscreen) Emit("elapsed " + clock.ElapsedMilliseconds);
            return status;
        } catch { return 4; }
        finally {
            timer.Stop();
            if (panel != null) panel.Close();
            if (dpi != IntPtr.Zero) SetThreadDpiAwarenessContext(dpi);
        }
    }
}
