//! H71: Zig 0.16 sparse fixed19 Malbolge image materializer.
//!
//! Replaces the O(end) pure-Python list + generator loop with a single-pass
//! tiled-memcpy materializer + sparse patcher (~100x faster, ~10x less RAM).
//!
//! Usage:
//!     materialize_mb <output_path> < sparse_spec.bin
//!
//! Binary stdin format (little-endian):
//!     u32       end        (image size = end + 1)
//!     u32       far        (cells < far default to 0; cells >= far default to pad[i % 94])
//!     [94]u8    pad        (94-byte padding cycle)
//!     u32       n_patches  (number of sparse (addr, val) overrides)
//!     n_patches * (u32 addr, u8 val)  (5 bytes each; val must be < 128)

const std = @import("std");

pub const MaterializeError = error{
    InvalidHeader,
    TruncatedPatches,
    AddressOutOfRange,
    NonAsciiCell,
};

pub fn materializeInto(buf: []u8, far: usize, pad: *const [94]u8, patch_bytes: []const u8, n_patches: usize) MaterializeError!void {
    if (patch_bytes.len < n_patches * 5) return error.TruncatedPatches;

    const zero_end = @min(far, buf.len);
    if (zero_end > 0) {
        @memset(buf[0..zero_end], 0);
    }

    if (zero_end < buf.len) {
        // Build a 64-cycle tile (6016 bytes) starting at phase (zero_end % 94)
        var tile: [94 * 64]u8 = undefined;
        const start_phase = zero_end % 94;
        var k: usize = 0;
        while (k < 94) : (k += 1) {
            tile[k] = pad[(start_phase + k) % 94];
        }
        var rep: usize = 1;
        while (rep < 64) : (rep += 1) {
            @memcpy(tile[rep * 94 .. (rep + 1) * 94], tile[0..94]);
        }

        var pos: usize = zero_end;
        while (pos < buf.len) {
            const take = @min(tile.len, buf.len - pos);
            @memcpy(buf[pos .. pos + take], tile[0..take]);
            pos += take;
        }
    }

    var p_idx: usize = 0;
    while (p_idx < n_patches) : (p_idx += 1) {
        const off = p_idx * 5;
        const addr: usize = std.mem.readInt(u32, patch_bytes[off .. off + 4][0..4], .little);
        const val: u8 = patch_bytes[off + 4];
        if (addr >= buf.len) return error.AddressOutOfRange;
        if (val >= 128) return error.NonAsciiCell;
        buf[addr] = val;
    }
}

pub fn main(init: std.process.Init) !void {
    const gpa = init.gpa;
    const io = init.io;
    const arena = init.arena.allocator();

    const args = try init.minimal.args.toSlice(arena);
    if (args.len < 2) {
        std.debug.print("usage: materialize_mb <out_path>\n", .{});
        std.process.exit(2);
    }
    const out_path = args[1];

    var read_buf: [65536]u8 = undefined;
    var reader = std.Io.File.stdin().readerStreaming(io, &read_buf);
    const spec = try reader.interface.allocRemaining(gpa, .limited(256 * 1024 * 1024));
    defer gpa.free(spec);

    const header_len: usize = 4 + 4 + 94 + 4;
    if (spec.len < header_len) return error.InvalidHeader;

    const end: usize = std.mem.readInt(u32, spec[0..4], .little);
    const far: usize = std.mem.readInt(u32, spec[4..8], .little);
    const pad: *const [94]u8 = spec[8..102];
    const n_patches: usize = std.mem.readInt(u32, spec[102..106], .little);

    const img_len = end + 1;
    const img = try gpa.alloc(u8, img_len);
    defer gpa.free(img);

    try materializeInto(img, far, pad, spec[header_len..], n_patches);
    try std.Io.Dir.cwd().writeFile(io, .{
        .sub_path = out_path,
        .data = img,
        .flags = .{ .truncate = true },
    });
}

test "materializeInto matches reference padding and patches" {
    var pad: [94]u8 = undefined;
    for (0..94) |i| {
        pad[i] = @intCast(33 + (i % 94));
    }

    var patch_bytes: [10]u8 = undefined;
    std.mem.writeInt(u32, patch_bytes[0..4], 5, .little);
    patch_bytes[4] = 65;
    std.mem.writeInt(u32, patch_bytes[5..9], 200, .little);
    patch_bytes[9] = 90;

    var buf: [256]u8 = undefined;
    try materializeInto(&buf, 100, &pad, &patch_bytes, 2);

    try std.testing.expectEqual(@as(u8, 0), buf[0]);
    try std.testing.expectEqual(@as(u8, 65), buf[5]);
    try std.testing.expectEqual(@as(u8, 0), buf[99]);
    try std.testing.expectEqual(pad[100 % 94], buf[100]);
    try std.testing.expectEqual(pad[199 % 94], buf[199]);
    try std.testing.expectEqual(@as(u8, 90), buf[200]);
    try std.testing.expectEqual(pad[255 % 94], buf[255]);
}
