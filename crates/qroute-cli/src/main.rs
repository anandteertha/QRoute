use std::path::PathBuf;
use std::process::ExitCode;

use clap::{Parser, Subcommand};
use qroute_core::{load_batch, load_hardware};
use qroute_router::{route_trivial, TrialConfig};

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
    /// Smoke-compile with the stub trivial router (not production routing).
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
    match cli.command {
        Commands::Validate { circuits, hardware } => match validate(circuits, hardware) {
            Ok(msg) => {
                println!("{msg}");
                ExitCode::SUCCESS
            }
            Err(err) => {
                eprintln!("qroute validate failed: {err}");
                ExitCode::FAILURE
            }
        },
        Commands::Compile {
            circuits,
            hardware,
            seed,
        } => match compile_stub(circuits, hardware, seed) {
            Ok(msg) => {
                println!("{msg}");
                ExitCode::SUCCESS
            }
            Err(err) => {
                eprintln!("qroute compile failed: {err}");
                ExitCode::FAILURE
            }
        },
    }
}

fn validate(circuits: PathBuf, hardware: PathBuf) -> Result<String, Box<dyn std::error::Error>> {
    let hw = load_hardware(&hardware)?;
    let batch = load_batch(&circuits)?;
    Ok(format!(
        "ok: {} circuits on hardware '{}' ({} qubits, {} edges)",
        batch.len(),
        hw.id,
        hw.num_physical,
        hw.edges.len()
    ))
}

fn compile_stub(
    circuits: PathBuf,
    hardware: PathBuf,
    seed: u64,
) -> Result<String, Box<dyn std::error::Error>> {
    let hw = load_hardware(&hardware)?;
    let batch = load_batch(&circuits)?;
    let cfg = TrialConfig {
        seed,
        heuristic: "stub".into(),
    };
    let mut lines = Vec::new();
    for c in &batch {
        let trial = route_trivial(c, &hw, &cfg)?;
        lines.push(format!(
            "{} status={} j={:.6} n2={}",
            trial.circuit_id, trial.status, trial.metrics.j, trial.metrics.n2
        ));
    }
    Ok(lines.join("\n"))
}
