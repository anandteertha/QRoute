use std::collections::HashMap;

use crate::error::CoreError;

/// Injective logical -> physical mapping with tracked idle physical slots.
#[derive(Debug, Clone)]
pub struct Mapping {
    logical_to_physical: Vec<Option<usize>>,
    physical_to_logical: Vec<Option<usize>>,
}

impl Mapping {
    pub fn trivial(num_logical: usize, num_physical: usize) -> Result<Self, CoreError> {
        let layout = (0..num_logical).map(|i| (i, i)).collect::<HashMap<_, _>>();
        Self::from_layout(num_logical, num_physical, &layout)
    }

    pub fn from_layout(
        num_logical: usize,
        num_physical: usize,
        layout: &HashMap<usize, usize>,
    ) -> Result<Self, CoreError> {
        if num_logical > num_physical {
            return Err(CoreError::InvalidInput(
                "not enough physical qubits for mapping".into(),
            ));
        }
        if layout.len() != num_logical {
            return Err(CoreError::InvalidInput(
                "layout must assign every logical qubit".into(),
            ));
        }
        let mut m = Self {
            logical_to_physical: vec![None; num_logical],
            physical_to_logical: vec![None; num_physical],
        };
        for (&logical, &physical) in layout {
            if logical >= num_logical || physical >= num_physical {
                return Err(CoreError::InvalidInput(
                    "layout index out of range".into(),
                ));
            }
            if m.physical_to_logical[physical].is_some() {
                return Err(CoreError::InvalidInput(
                    "layout is not injective".into(),
                ));
            }
            m.logical_to_physical[logical] = Some(physical);
            m.physical_to_logical[physical] = Some(logical);
        }
        if !m.is_injective() {
            return Err(CoreError::InvalidInput("layout is not injective".into()));
        }
        Ok(m)
    }

    pub fn num_logical(&self) -> usize {
        self.logical_to_physical.len()
    }

    pub fn num_physical(&self) -> usize {
        self.physical_to_logical.len()
    }

    pub fn physical_of(&self, logical: usize) -> Option<usize> {
        self.logical_to_physical.get(logical).copied().flatten()
    }

    pub fn logical_of(&self, physical: usize) -> Option<usize> {
        self.physical_to_logical.get(physical).copied().flatten()
    }

    pub fn to_layout(&self) -> HashMap<usize, usize> {
        let mut out = HashMap::new();
        for (logical, slot) in self.logical_to_physical.iter().enumerate() {
            if let Some(physical) = slot {
                out.insert(logical, *physical);
            }
        }
        out
    }

    pub fn apply_swap(&mut self, p: usize, q: usize) -> Result<(), CoreError> {
        if p >= self.physical_to_logical.len() || q >= self.physical_to_logical.len() {
            return Err(CoreError::InvalidInput("swap endpoint out of range".into()));
        }
        let lp = self.physical_to_logical[p];
        let lq = self.physical_to_logical[q];
        self.physical_to_logical[p] = lq;
        self.physical_to_logical[q] = lp;
        if let Some(l) = lp {
            self.logical_to_physical[l] = Some(q);
        }
        if let Some(l) = lq {
            self.logical_to_physical[l] = Some(p);
        }
        Ok(())
    }

    pub fn is_injective(&self) -> bool {
        let mut seen = vec![false; self.physical_to_logical.len()];
        for slot in &self.logical_to_physical {
            let Some(p) = slot else {
                return false;
            };
            if *p >= seen.len() || seen[*p] {
                return false;
            }
            seen[*p] = true;
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn swap_preserves_injectivity() {
        let mut m = Mapping::trivial(3, 5).unwrap();
        m.apply_swap(0, 2).unwrap();
        assert!(m.is_injective());
        assert_eq!(m.physical_of(0), Some(2));
        assert_eq!(m.physical_of(2), Some(0));
        assert_eq!(m.logical_of(2), Some(0));
    }
}
