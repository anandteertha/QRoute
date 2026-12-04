use std::path::PathBuf;
use std::process::ExitCode;

use clap::{Parser, Subcommand};
use qroute_core::{load_batch, load_hardware, Circuit};
use qroute_router::{run_trial, TrialConfig};
use serde_json::json;

#[derive(Parser, Debug)]
#[command(name = "qroute", about = "QRoute: budget-aware quantum circuit compilation")]
struct Cli {
    #[command(subcommand)]
    command: Commands,
}

#[derive(Subcommand, Debug)]
enum Commands {
    /// Validate circuit batch + hardware JSON fixtures.
    Validate {
        #[arg(long)]
        circuits: PathBuf,
        #[arg(long)]
        hardware: PathBuf,
    },
    /// Run one seeded routing trial and print JSON (for Python subprocess backend).
    Trial {
        /// Path to a single circuit JSON object, or a batch file with --circuit-id.
        #[arg(long)]
        circuit: PathBuf,
        #[arg(long)]
        hardware: PathBuf,
        #[arg(long, default_value_t = 42)]
        seed: u64,
        /// When --circuit points at a batch, select this id.
        #[arg(long)]
        circuit_id: Option<String>,
        #[arg(long, default_value = "basic")]
        heuristic: String,
        /// Optional JSON object {"0":0,"1":1,...} for the initial layout.
        #[arg(long)]
        layout_json: Option<String>,
    },
    /// Compile every circuit in a batch; print JSON array of trial results.
    Compile {
        #[arg(long)]
        circuits: PathBuf,
        #[arg(long)]
        hardware: PathBuf,
        #[arg(long, default_value_t = 42)]
        seed: u64,
    },
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    let result = match cli.command {
        Commands::Validate { circuits, hardware } => validate(circuits, hardware),
        Commands::Trial {
            circuit,
            hardware,
            seed,
            circuit_id,
            heuristic,
            layout_json,
        } => trial(circuit, hardware, seed, circuit_id, heuristic, layout_json),
        Commands::Compile {
            circuits,
            hardware,
            seed,
        } => compile_batch(circuits, hardware, seed),
    };
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("qroute error: {err}");
            ExitCode::FAILURE
        }
    }
}

fn validate(circuits: PathBuf, hardware: PathBuf) -> Result<(), Box<dyn std::error::Error>> {
    let hw = load_hardware(&hardware)?;
    let batch = load_batch(&circuits)?;
    println!(
        "ok: {} circuits on hardware '{}' ({} qubits, {} edges)",
        batch.len(),
        hw.id,
        hw.num_physical,
        hw.edges.len()
    );
    Ok(())
}

fn load_one_circuit(
    path: PathBuf,
    circuit_id: Option<String>,
) -> Result<Circuit, Box<dyn std::error::Error>> {
    let text = std::fs::read_to_string(&path)?;
    if let Ok(c) = serde_json::from_str::<Circuit>(&text) {
        c.validate()?;
        return Ok(c);
    }
    let batch = load_batch(&path)?;
    if let Some(id) = circuit_id {
        batch
            .into_iter()
            .find(|c| c.id == id)
            .ok_or_else(|| format!("circuit id '{id}' not found").into())
    } else if batch.len() == 1 {
        Ok(batch.into_iter().next().unwrap())
    } else {
        Err("batch provided without --circuit-id".into())
    }
}

fn trial(
    circuit_path: PathBuf,
    hardware: PathBuf,
    seed: u64,
    circuit_id: Option<String>,
    heuristic: String,
    layout_json: Option<String>,
) -> Result<(), Box<dyn std::error::Error>> {
    let hw = load_hardware(&hardware)?;
    let circuit = load_one_circuit(circuit_path, circuit_id)?;
    let initial_layout = match layout_json {
        Some(s) => Some(serde_json::from_str(&s)?),
        None => None,
    };
    let cfg = TrialConfig {
        seed,
        heuristic,
        initial_layout,
        lookahead: 20,
        lambda: 0.5,
    };
    let result = run_trial(&circuit, &hw, &cfg)?;
    println!("{}", serde_json::to_string_pretty(&result)?);
    Ok(())
}

fn compile_batch(
    circuits: PathBuf,
    hardware: PathBuf,
    seed: u64,
) -> Result<(), Box<dyn std::error::Error>> {
    let hw = load_hardware(&hardware)?;
    let batch = load_batch(&circuits)?;
    let mut out = Vec::new();
    for (i, c) in batch.iter().enumerate() {
        let cfg = TrialConfig {
            seed: seed.wrapping_add(i as u64),
            heuristic: "basic".into(),
            initial_layout: None,
            lookahead: 20,
            lambda: 0.5,
        };
        out.push(run_trial(c, &hw, &cfg)?);
    }
    println!("{}", serde_json::to_string_pretty(&json!(out))?);
    Ok(())
}
