#!/usr/bin/env python3
"""Maze shortest-path solver for the make.fun Python 3.13 bounty.

A test file holds several mazes separated by one blank line.  Each
maze is a rectangle of '#', '.', 'S' and 'E' cells; the answer for a
maze is the number of 4-directional moves on a shortest S-to-E path,
or -1 when E is unreachable.  Answers are written one per line, in
file order.  Input comes from /input/<id>.in (answers to
/output/<id>.out) when that directory holds a test, else stdin.

Three search engines, picked per maze by size and wall density:

* Bidirectional breadth-first search over a wall-padded byte grid,
  always expanding the smaller frontier.  Best when walls dominate
  (corridor networks) and for small mazes, where setup cost matters
  more than per-layer cost.
* Bit-parallel BFS for open grids: the whole maze is one Python
  big integer, one bit per cell plus a permanently-walled padding
  bit at the end of each row, so a frontier expansion is four
  shifts and an AND, all executed in C.  The padding bit makes
  left/right shifts unable to wrap into the next row.
* If that frontier stays narrow for many layers (a winding
  corridor hiding in an open-looking grid), the bit search hands
  over to plain cell-by-cell BFS from its current frontier, which
  bounds the remaining work by the number of open cells instead of
  path length times grid size.
"""

import os
import sys

# Byte translation tables.
_TO_BIT = bytes(49 if b == 35 else 48 for b in range(256))   # '#'->'1', else '0'
_TO_WALL = bytes(1 if b == 35 else 0 for b in range(256))    # '#'->1, else 0

# Hand over from bit-parallel to cell BFS once the search is deep
# and the frontier is still this narrow.
_HANDOVER_DEPTH = 40
_HANDOVER_WIDTH = 96


def _padded(rows_data, height, width):
    """Wall-padded byte grid: 1 = wall or border, 0 = open cell.

    Returns (grid, stride); cell (r, c) sits at (r+1)*stride + c+1,
    so the four neighbours are always in bounds.
    """
    stride = width + 2
    border = b"\x01" * stride
    chunks = [border]
    for r in range(height):
        row = rows_data[r * width:(r + 1) * width]
        chunks.append(b"\x01" + row.translate(_TO_WALL) + b"\x01")
    chunks.append(border)
    return bytearray(b"".join(chunks)), stride


def _two_ended(rows_data, height, width):
    """Bidirectional BFS.  Marks: 2 = reached from S, 3 = from E.

    Both sides advance a whole level at a time and the smaller
    frontier goes first, so the first time an expansion steps onto
    a cell marked by the other side, the summed depths are the
    shortest distance: any shorter route would have met earlier.
    """
    grid, stride = _padded(rows_data, height, width)
    sr, sc = divmod(rows_data.index(83), width)   # 'S'
    er, ec = divmod(rows_data.index(69), width)   # 'E'
    start = (sr + 1) * stride + sc + 1
    goal = (er + 1) * stride + ec + 1
    grid[start] = 2
    grid[goal] = 3
    front_a = [start]
    front_b = [goal]
    dist_a = 0
    dist_b = 0
    while front_a and front_b:
        if len(front_a) <= len(front_b):
            dist_a += 1
            nxt = []
            push = nxt.append
            for cell in front_a:
                nb = cell - 1
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 2; push(nb)
                elif mark == 3:
                    return dist_a + dist_b
                nb = cell + 1
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 2; push(nb)
                elif mark == 3:
                    return dist_a + dist_b
                nb = cell - stride
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 2; push(nb)
                elif mark == 3:
                    return dist_a + dist_b
                nb = cell + stride
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 2; push(nb)
                elif mark == 3:
                    return dist_a + dist_b
            front_a = nxt
        else:
            dist_b += 1
            nxt = []
            push = nxt.append
            for cell in front_b:
                nb = cell - 1
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 3; push(nb)
                elif mark == 2:
                    return dist_a + dist_b
                nb = cell + 1
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 3; push(nb)
                elif mark == 2:
                    return dist_a + dist_b
                nb = cell - stride
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 3; push(nb)
                elif mark == 2:
                    return dist_a + dist_b
                nb = cell + stride
                mark = grid[nb]
                if mark == 0:
                    grid[nb] = 3; push(nb)
                elif mark == 2:
                    return dist_a + dist_b
            front_b = nxt
    return -1


def _finish_by_cells(rows_data, height, width, seen_bits, front_bits, depth):
    """Continue a bit-parallel BFS cell by cell.

    Bit layout matches _bit_bfs: row stride is width+1 (one padding
    bit per row), first cell in the most significant bit.
    """
    grid, stride = _padded(rows_data, height, width)
    er, ec = divmod(rows_data.index(69), width)
    goal = (er + 1) * stride + ec + 1
    pstride = width + 1
    total = height * pstride

    # Mark every already-seen cell blocked, row by row.
    seen_bytes = seen_bits.to_bytes((total + 7) // 8, "big")
    # Drop the leading pad bits so byte/bit offsets line up.
    skip = len(seen_bytes) * 8 - total
    for r in range(height):
        row_start = r * pstride + skip
        # Extract this row's width bits as an integer.
        first_byte = row_start // 8
        last_byte = (row_start + width + 7) // 8
        chunk = int.from_bytes(seen_bytes[first_byte:last_byte], "big")
        shift = last_byte * 8 - (row_start + width)
        row_bits = (chunk >> shift) & ((1 << width) - 1)
        base = (r + 1) * stride + 1
        while row_bits:
            low = row_bits & -row_bits
            grid[base + (width - low.bit_length())] = 1
            row_bits ^= low

    frontier = []
    bits = front_bits
    while bits:
        low = bits & -bits
        pos = total - low.bit_length()
        r, c = divmod(pos, pstride)
        frontier.append((r + 1) * stride + c + 1)
        bits ^= low

    while frontier:
        depth += 1
        nxt = []
        push = nxt.append
        for cell in frontier:
            nb = cell - 1
            if not grid[nb]:
                if nb == goal:
                    return depth
                grid[nb] = 1; push(nb)
            nb = cell + 1
            if not grid[nb]:
                if nb == goal:
                    return depth
                grid[nb] = 1; push(nb)
            nb = cell - stride
            if not grid[nb]:
                if nb == goal:
                    return depth
                grid[nb] = 1; push(nb)
            nb = cell + stride
            if not grid[nb]:
                if nb == goal:
                    return depth
                grid[nb] = 1; push(nb)
        frontier = nxt
    return -1


def _bit_bfs(rows_data, height, width):
    """Bit-parallel BFS over one big integer (see module docstring)."""
    pstride = width + 1
    total = height * pstride
    joined = b"#".join(
        rows_data[r * width:(r + 1) * width] for r in range(height)
    ) + b"#"
    walls = int(joined.translate(_TO_BIT), 2)
    unreached = ((1 << total) - 1) & ~walls

    sr, sc = divmod(rows_data.index(83), width)
    er, ec = divmod(rows_data.index(69), width)
    goal_bit = 1 << (total - 1 - (er * pstride + ec))
    frontier = 1 << (total - 1 - (sr * pstride + sc))
    unreached ^= frontier
    seen = frontier
    depth = 0
    while frontier:
        frontier = (
            (frontier >> 1) | (frontier << 1)
            | (frontier >> pstride) | (frontier << pstride)
        ) & unreached
        depth += 1
        if frontier & goal_bit:
            return depth
        unreached ^= frontier
        seen |= frontier
        if depth >= _HANDOVER_DEPTH and frontier.bit_count() <= _HANDOVER_WIDTH:
            return _finish_by_cells(
                rows_data, height, width, seen, frontier, depth)
    return -1


def _distance(rows_data, height, width):
    cells = height * width
    walls = rows_data.count(35)   # '#'
    if walls == 0:
        sr, sc = divmod(rows_data.index(83), width)
        er, ec = divmod(rows_data.index(69), width)
        return abs(sr - er) + abs(sc - ec)
    # Small mazes and wall-dense corridor networks: two-ended search
    # explores far less than a whole-grid frontier.
    if cells <= 4096 or walls * 20 >= cells * 7:
        return _two_ended(rows_data, height, width)
    return _bit_bfs(rows_data, height, width)


def solve(data):
    """Solve one whole test file (bytes) and return answer bytes."""
    if not data.strip():
        return b""
    answers = []
    for block in data.strip(b"\n").split(b"\n\n"):
        lines = block.split(b"\n")
        answers.append(str(_distance(b"".join(lines), len(lines), len(lines[0]))))
    return ("\n".join(answers) + "\n").encode()


def main():
    if os.path.isdir("/input"):
        names = [n for n in os.listdir("/input") if n.endswith(".in")]
        if names:
            os.makedirs("/output", exist_ok=True)
            for name in names:
                with open(os.path.join("/input", name), "rb") as fh:
                    result = solve(fh.read())
                with open(os.path.join("/output", name[:-3] + ".out"), "wb") as fh:
                    fh.write(result)
            return
    data = sys.stdin.buffer.read()
    if data.strip():
        sys.stdout.buffer.write(solve(data))


if __name__ == "__main__":
    main()
