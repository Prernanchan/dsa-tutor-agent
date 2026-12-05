"""The 28-day plan: graphs first, then core DSA.

Edit this list to change the plan, then re-run:  python -m app.db.setup
"""

from app.db.database import Conn

# (day, topic, focus, difficulty)
CURRICULUM: list[tuple[int, str, str, str]] = [
    # Week 1-2: graphs
    (1, "Graph basics", "Adjacency list vs matrix, directed/undirected, degrees", "easy"),
    (2, "BFS", "Queue-based traversal, levels, visited set", "easy"),
    (3, "DFS", "Recursive and iterative DFS, recursion stack", "easy"),
    (4, "Grid graphs", "Flood fill, number of islands, 4-directional moves", "medium"),
    (5, "Shortest path (unweighted)", "BFS distances, multi-source BFS, rotting oranges", "medium"),
    (6, "Cycle detection", "Undirected via parent, directed via colors (white/gray/black)", "medium"),
    (7, "Union-Find basics", "Parent array, find with path compression, union by rank", "medium"),
    (8, "Union-Find applications", "Connected components, redundant connection, Kruskal's MST", "medium"),
    (9, "Topological sort (Kahn)", "DAGs, in-degree, BFS-based ordering", "medium"),
    (10, "Topological sort (DFS)", "Post-order DFS, course schedule I/II", "medium"),
    (11, "Dijkstra", "Weighted shortest path with a min-heap", "hard"),
    (12, "Graphs review", "Mixed problems: choose BFS, DFS, DSU or topo sort", "hard"),
    # Week 2-4: core DSA
    (13, "Arrays & hashing", "Hash maps/sets, frequency counting, two-sum pattern", "easy"),
    (14, "Two pointers", "Sorted arrays, pair sums, removing duplicates", "easy"),
    (15, "Sliding window", "Fixed and variable windows, longest substring", "medium"),
    (16, "Prefix sums", "Range sums, subarray sum equals k", "medium"),
    (17, "Binary search", "Classic search, search on answer, boundaries", "medium"),
    (18, "Stacks", "Valid parentheses, monotonic stack, next greater element", "medium"),
    (19, "Linked lists", "Reverse, fast/slow pointers, merge lists", "easy"),
    (20, "Recursion & backtracking", "Subsets, permutations, combination sum", "medium"),
    (21, "Binary trees", "Pre/in/post-order, level order, height", "easy"),
    (22, "Binary search trees", "Insert, search, validate BST, kth smallest", "medium"),
    (23, "Heaps", "heapq, top-k elements, merge k sorted lists", "medium"),
    (24, "Intervals & greedy", "Merge intervals, meeting rooms, activity selection", "medium"),
    (25, "Dynamic programming 1D", "Climbing stairs, house robber, memo vs tabulation", "medium"),
    (26, "Dynamic programming 2D", "Grid paths, LCS, knapsack", "hard"),
    (27, "Tries", "Insert/search/prefix, word search", "medium"),
    (28, "Final review", "Mixed interview-style problems across all topics", "hard"),
]

TOTAL_DAYS = len(CURRICULUM)


def seed_curriculum(conn: Conn) -> int:
    """Insert or update all days. Safe to run again after editing the list."""
    conn.executemany(
        """
        INSERT INTO curriculum (day, topic, focus, difficulty)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(day) DO UPDATE SET
            topic = excluded.topic,
            focus = excluded.focus,
            difficulty = excluded.difficulty
        """,
        CURRICULUM,
    )
    conn.commit()
    return len(CURRICULUM)
