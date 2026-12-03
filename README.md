# Destination Dispatch Elevator System Simulation

A discrete-time Destination Dispatch elevator simulator supporting configurable elevator banks, floor counts, car capacities, multiple scheduling algorithms, express sky-lobby routing, timestamped position logging, and passenger statistics.

## Simulation Walkthrough

![ShaftLab Simulation Walkthrough](public/demo/shaftlab_simulation_demo.gif)

*Recording of ShaftLab running Morning Up-Peak Rush (live multi-shaft dispatch, passenger boarding/drop-offs, summary statistics, and space-time trajectory analytics). Full video: [`public/demo/shaftlab_simulation_demo.webm`](public/demo/shaftlab_simulation_demo.webm).*

## Running on Windows (PowerShell / Command Prompt)

This Python implementation uses **only the Python standard library** (Python 3.9+), so there are no external packages to install and no Unix-specific dependencies.

1. Save `elevator_sim.py` and a `requests.csv` file in the same folder:

```csv
time,id,source,dest
0,passenger1,1,51
0,passenger2,1,37
10,passenger3,20,1
```

2. Run from **Windows PowerShell** or **Command Prompt**:

```powershell
py -3 elevator_sim.py --input requests.csv --elevators 4 --floors 55 --capacity 8 --algorithm nearest_eta --output-log elevator_positions.csv
```

*(If `py` is not on PATH, use `python elevator_sim.py ...`.)*

### Running the Web Workbench Locally on Windows

```powershell
npm install
npm run dev
```

Open `http://localhost:3000` in your browser.

## Scheduling Algorithm Benchmarks (ShaftLab Reference Results)

The tables below match the **ShaftLab Analytics Benchmark** (using `fairness = 0.25`). Note that `Zone + Express` enables Express Upper Bank automatically, while the other three rows run with Express disabled.

### 1. Morning Up-Peak Rush Hour
*Scenario: `morning_rush` · 24 requests (heavy Lobby Floor 1 departures + inter-floor calls) · 4 elevators · 55 floors · max capacity 8 pax/car*

| Algorithm | Avg Wait | Max Wait | Avg Total | Max Total | Horizon (Ticks) | Car-Floors Moved | Jain's Fairness (JFI) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Nearest-ETA LOOK** | **29.13** | **55** | **64.71** | **102** | **122** | **427** | **0.906** |
| **Nearest Car (SCAN)** | 39.08 | 104 | 74.67 | 139 | 148 | 504 | 0.850 |
| **Round Robin** | 54.17 | 104 | 89.75 | 150 | 153 | 578 | 0.890 |
| **Zone + Express** | 62.79 | 186 | 98.38 | 235 | 264 | 497 | 0.703 |

### 2. Evening Down-Peak Rush Hour
*Scenario: `evening_downpeak` · 20 requests (simultaneous upper-floor departures descending to Lobby Floor 1) · 4 elevators · 55 floors · max capacity 6 pax/car*

| Algorithm | Avg Wait | Max Wait | Avg Total | Max Total | Horizon (Ticks) | Car-Floors Moved | Jain's Fairness (JFI) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Nearest-ETA LOOK** | **36.10** | **57** | **72.55** | **108** | **109** | 378 | 0.940 |
| **Nearest Car (SCAN)** | 46.70 | 72 | 83.15 | 108 | 109 | 382 | 0.968 |
| **Round Robin** | 52.90 | 76 | 89.35 | 108 | 111 | 412 | **0.982** |
| **Zone + Express** | 94.60 | 232 | 131.05 | 264 | 265 | **344** | 0.755 |

**Key Takeaways:**
- **Nearest-ETA LOOK** achieves the lowest average wait and total times in both Morning Up-Peak (`29.13` wait / `64.71` total) and Evening Down-Peak (`36.10` wait / `72.55` total), cutting wait time by **31–46%** compared to Round Robin.
- **Round Robin** yields the highest Jain's Fairness Index during uniform Evening Down-Peak (`0.982`) because every car takes a similar load, at the expense of higher wait time (`52.90`) and higher energy/mileage (`412` car-floors).
- **Zone + Express** with only 4 cars funnels all upper-floor traffic onto a single express car (Car 4), creating a single-car bottleneck (`264–265` ticks) on these 4-car datasets—demonstrating why express zoning requires sufficient bank size (e.g., 6+ cars) or concentrated sky-lobby demand to outperform dynamic ETA dispatch.

---

## Scheduling Algorithms (High-Level Overview)

All four schedulers enforce the **Destination Dispatch** contract: requests are revealed strictly at `current_time >= request.time` (no future peeking), passengers specify `(source, dest)` up front, and assignments are permanent once made. All cars execute a capacity-aware **LOOK** directional sweep (serving all stops in their current travel direction before reversing).

1. **Nearest-ETA LOOK (`nearest_eta` — Smart Destination Dispatch)**
   - **How it schedules:** When a request arrives, the dispatcher clones every eligible car's current state (onboard passengers + assigned waiting queue) and simulates its remaining LOOK sweep *with* and *without* the candidate passenger.
   - **Optimization objective:** Picks the car that minimizes the sum of the new passenger's predicted total time, the marginal delay added to existing passengers on that car, and a fairness penalty based on queue age.
   - **Best for:** General mixed traffic, rush hours, and minimizing both average wait and total trip times.

2. **Zone-Based + Express Bank (`zone_express`)**
   - **How it schedules:** Partitions the building's floors into contiguous local zones (e.g., Low, Mid, High-Local) assigned to local cars, while reserving express cars for Lobby (Floor 1) and upper-zone floors (`>= cutoff`).
   - **Optimization objective:** Routes Lobby-to-upper-zone and upper-zone-to-Lobby trips to express cars and local trips to the car covering that floor's zone, breaking intra-zone ties with `Nearest-ETA LOOK`.
   - **Trade-off:** Reduces intermediate stops on large 6+ car sky-lobby buildings, but reduces fleet flexibility in smaller 4-car banks when traffic is skewed toward one zone.

3. **Nearest Car — Directional SCAN (`nearest_car`)**
   - **How it schedules:** Uses a fast O(1) heuristic score per car combining Manhattan floor distance `|car.floor - source|`, direction alignment penalty (whether the car is idle, approaching in the same direction, or has already passed the floor), a full-car penalty, and current load ratio.
   - **Trade-off:** Much simpler and faster than full LOOK rollout simulation, though it does not account for downstream detour stops already queued in a car.

4. **Round Robin (`round_robin` — Baseline)**
   - **How it schedules:** Cycles incoming requests evenly across all eligible cars (`car 1 -> car 2 -> ... -> car N`) regardless of car position, direction, or existing queue load.
   - **Trade-off:** Guarantees uniform assignment counts per car, serving as an intuitive baseline to measure how much intelligent dispatch saves in wait time and car mileage.

### Special Note: Fairness Priority (`--fairness`)

The **Fairness Priority** variable (`0.0` to `1.0`, default `0.25` / `25%`) controls the trade-off between **aggregate efficiency** and **worst-case passenger wait protection** in `nearest_eta` and `zone_express`:

- **At `0.0` (Pure Efficiency):** The scheduler strictly minimizes total passenger time across the system. Cars already making a sweep may absorb many convenient requests while an isolated inter-floor call waits longer.
- **At `0.25`–`0.50` (Balanced):** Applies a moderate penalty proportional to the oldest waiting passenger's age (`max_wait`) and queue depth (`len(car.waiting)`), while discounting marginal delay weight slightly (`1 - 0.35 * fairness`).
- **At `1.0` (Fairness First):** Strongly steers new passengers away from cars with aging queues, bounding maximum wait times and improving Jain's Fairness Index at a small cost to average travel efficiency.

### Special Note: Express Upper Bank (`--express`)

When **Express Upper Bank** is enabled (requires `>= 2` elevators):

- **Bank Split:** `max(1, num_elevators // 3)` cars are designated as **Express** cars (e.g., 1 of 4 cars, or 2 of 6 cars); the remaining cars serve as **Local** cars.
- **Express Cutoff:** Calculated as `cutoff = max(2, ceil(num_floors * 0.5))` (Floor `28` in a `55`-floor building, Floor `30` in a `60`-floor building).
- **Floor Eligibility (`can_serve`):** Express cars serve **only Floor 1 (Lobby) and floors `>= cutoff`**, skipping intermediate local floors `2 .. cutoff - 1`.
- **Dispatch Guarantee:** Every scheduler filters candidate cars through `can_serve` before assignment so an express car is never assigned a passenger whose origin or destination lies in the skipped local band. Note that enabling `--express` on a small 4-car fleet during mixed traffic restricts local/mid-rise trips to 3 cars, which can raise wait times unless upper-zone lobby traffic dominates.

## Assumptions, Simplifications & Trade-offs

- **Instantaneous Door Dwell**: Boarding and drop-off happen within the same discrete tick as arrival at a floor (configurable as a future dwell-time parameter).
- **Single-Speed Kinematics**: Acceleration/deceleration curves are abstracted to a constant 1 floor/tick velocity.
- **Fairness vs. Efficiency**: Pure efficiency favors batching lobby departures and deferring isolated inter-floor calls; increasing `--fairness` penalizes cars with aging waiting passengers to bound maximum wait times.

## Future Improvements

- Add door open/close dwell penalties and kinematics acceleration profiles.
- Support dynamic express-cutoff optimization based on live traffic histograms.
- Model group arrival bursts and lobby turnstile batching.
