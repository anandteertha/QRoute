use std::collections::VecDeque;

use qroute_core::Hardware;

/// All-pairs hop distances on an undirected coupling graph.
#[derive(Debug, Clone)]
pub struct DistanceMatrix {
    n: usize,
    dist: Vec<Vec<u32>>,
    adj: Vec<Vec<usize>>,
}

impl DistanceMatrix {
    pub fn from_hardware(hardware: &Hardware) -> Self {
        let n = hardware.num_physical;
        let mut adj = vec![Vec::new(); n];
        for (u, v) in hardware.undirected_edges() {
            adj[u].push(v);
            adj[v].push(u);
        }
        let mut dist = vec![vec![u32::MAX; n]; n];
        for s in 0..n {
            dist[s][s] = 0;
            let mut q = VecDeque::from([s]);
            while let Some(cur) = q.pop_front() {
                let d = dist[s][cur];
                for &nxt in &adj[cur] {
                    if dist[s][nxt] == u32::MAX {
                        dist[s][nxt] = d + 1;
                        q.push_back(nxt);
                    }
                }
            }
        }
        Self { n, dist, adj }
    }

    pub fn hop(&self, a: usize, b: usize) -> u32 {
        self.dist[a][b]
    }

    pub fn neighbors(&self, p: usize) -> &[usize] {
        &self.adj[p]
    }

    pub fn shortest_path(&self, start: usize, goal: usize) -> Option<Vec<usize>> {
        if start >= self.n || goal >= self.n || self.dist[start][goal] == u32::MAX {
            return None;
        }
        if start == goal {
            return Some(vec![start]);
        }
        // Reconstruct via BFS parents from start.
        let mut parent = vec![None; self.n];
        let mut seen = vec![false; self.n];
        let mut q = VecDeque::from([start]);
        seen[start] = true;
        while let Some(cur) = q.pop_front() {
            if cur == goal {
                break;
            }
            for &nxt in &self.adj[cur] {
                if !seen[nxt] {
                    seen[nxt] = true;
                    parent[nxt] = Some(cur);
                    q.push_back(nxt);
                }
            }
        }
        if !seen[goal] {
            return None;
        }
        let mut path = vec![goal];
        let mut cur = goal;
        while cur != start {
            cur = parent[cur]?;
            path.push(cur);
        }
        path.reverse();
        Some(path)
    }
}
