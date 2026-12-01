#!/usr/bin/env python3
"""
Destination Dispatch Elevator System Simulation
Cross-platform Python 3.9+ standard-library implementation (Windows / macOS / Linux).
"""

from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

# Frozen makes instances of dataclass immutable. Elevator request is immutable so request records can never be mutated during simulation
@dataclass(frozen=True)
class ElevatorRequest:
    time: int
    id: str
    source: int
    dest: int

# Tracks passengers lifecycle after they arrive in the system.
@dataclass
class PassengerState:
    id: str
    request_time: int
    source: int
    dest: int
    assigned_elevator_id: int
    pickup_time: Optional[int] = None
    dropoff_time: Optional[int] = None
    status: str = "waiting"  # waiting | onboard | completed

# Tracks elevators live state. 
@dataclass
class ElevatorCar:
    id: int # 1...N
    floor: int = 1 # 1...N
    direction: int = 0  # 1 = UP, -1 = DOWN, 0 = IDLE
    is_express: bool = False # say elevator runs from 22-55 floors only
    zone_range: Optional[Tuple[int, int]] = None
    onboard: List[PassengerState] = field(default_factory=list) #Currently onboard passengers
    waiting: List[PassengerState] = field(default_factory=list) #Passengers waiting for this elevator
    total_floors_moved: int = 0
    
    # Performs a deep copy of ElevatorCar and its PassengerState objects. This is used for estimate_look_cost() decide which elevator should take a new passenger
    # Since this is defined inside ElevatorCar, we use "ElevatorCar" forward reference to avoid a Name error as Elevator car is not fully defined yet.
    def clone(self) -> "ElevatorCar":
        return ElevatorCar(
            id=self.id,
            floor=self.floor,
            direction=self.direction,
            is_express=self.is_express,
            zone_range=self.zone_range,
            onboard=[
                PassengerState(
                    p.id,
                    p.request_time,
                    p.source,
                    p.dest,
                    p.assigned_elevator_id,
                    p.pickup_time,
                    p.dropoff_time,
                    p.status,
                )
                for p in self.onboard
            ],
            waiting=[
                PassengerState(
                    p.id,
                    p.request_time,
                    p.source,
                    p.dest,
                    p.assigned_elevator_id,
                    p.pickup_time,
                    p.dropoff_time,
                    p.status,
                )
                for p in self.waiting
            ],
            total_floors_moved=self.total_floors_moved,
        )

# CSV Request parser class.
def parse_requests_csv(csv_path: Path, num_floors: int) -> List[ElevatorRequest]:
    requests: List[ElevatorRequest] = []
    seen_ids = set()
    # Strips utf-8 BOM that windows excel often prepends to a CSV file. Lines 93-104 skip blank lines and comments lines starting with #
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        for line_no, row in enumerate(reader, start=1):
            if not row or row[0].strip().startswith("#"):
                continue
            if line_no == 1 and [c.strip().lower() for c in row] == [
                "time",
                "id",
                "source",
                "dest",
            ]:
                continue
            if len(row) != 4:
                raise ValueError(f"Line {line_no}: expected 4 columns, got {len(row)}")
            # lines 106-121 converts time,source,dest to ints and checks for errors like negative time, duplicate ids, and floors outside the valid range
            t = int(row[0].strip())
            pax_id = row[1].strip()
            src = int(row[2].strip())
            dst = int(row[3].strip())

            if t < 0:
                raise ValueError(f"Line {line_no}: time must be >= 0")
            if not pax_id or pax_id in seen_ids:
                raise ValueError(f"Line {line_no}: duplicate or empty id '{pax_id}'")
            if not (1 <= src <= num_floors) or not (1 <= dst <= num_floors):
                raise ValueError(
                    f"Line {line_no}: floors ({src} -> {dst}) outside [1..{num_floors}]"
                )

            seen_ids.add(pax_id)
            requests.append(ElevatorRequest(time=t, id=pax_id, source=src, dest=dst))
    # Line 125 requests.sort ensures requests are arranged chronologically by time so that simulation processes them in order
    requests.sort(key=lambda r: r.time)
    return requests

# Checks if there is any reason to keep moving in direction +1(up)/-1(down)
def has_target_in_direction(car: ElevatorCar, direction: int, max_capacity: int) -> bool:
    #  if theres a passenger onboard this elevator whose destination is in the direction that that the elevator is moving, return True
    for p in car.onboard:
        if (p.dest - car.floor) * direction > 0:
            return True
    # If car has capacity for more passengers 
    # and there are waiting passengers whose source is in the currnet direction of elevator travel, 
    # or if they are on the same floor (not onboard yet) and their destination is in the direction of travel, return True
    if len(car.onboard) < max_capacity:
        for p in car.waiting:
            if (p.source - car.floor) * direction > 0:
                return True
            if p.source == car.floor and (p.dest - p.source) * direction > 0:
                return True
    return False


def resolve_look_direction(car: ElevatorCar, max_capacity: int) -> int:
    # If no passengers return idle
    if not car.onboard and not car.waiting:
        return 0
    # If elevator is moving, check if there are any passengers onboard or waiting in the current direction of travel. If so, keep moving in that direction. 
    #   If not, check if there are any passengers in the opposite direction. If yes, reverse direction. 
    if car.direction in (1, -1):
        if has_target_in_direction(car, car.direction, max_capacity):
            return car.direction
        opposite = -car.direction
        if has_target_in_direction(car, opposite, max_capacity):
            return opposite
    # If elevator is not moving, 
        #   check if there are any passengers onboard and return the direction to their destination. 
        #   If not, check if there are any waiting passengers and return the direction to their source or destination. 
    if car.onboard:
        first = car.onboard[0]
        if first.dest != car.floor:
            return 1 if first.dest > car.floor else -1

    if car.waiting:
        oldest = min(car.waiting, key=lambda p: p.request_time)
        if oldest.source != car.floor:
            return 1 if oldest.source > car.floor else -1
        if oldest.dest != oldest.source:
            return 1 if oldest.dest > oldest.source else -1
    # If none of these conditions are met, return idle.
    return 0


def process_car_at_tick(car: ElevatorCar, tick: int, max_capacity: int) -> None:
    remaining_onboard: List[PassengerState] = []
    for p in car.onboard:
        # Drop off passengers whose destination is the current floor and mark them as completed. 
        if p.dest == car.floor:
            p.dropoff_time = tick
            p.status = "completed"
        # Keep passenger aboard if their destination is not the current floor. Add to remaining_onboard list
        else:
            remaining_onboard.append(p)
    car.onboard = remaining_onboard

    still_waiting: List[PassengerState] = []
    for p in car.waiting:
        # edge case: if passenger's source and destination are the same floor, mark them as completed immediately. Time=0
        if p.source == car.floor and p.dest == car.floor:
            p.pickup_time = tick
            p.dropoff_time = tick
            p.status = "completed"
        # Otherwise add passenger to temp still_waiting list
        else:
            still_waiting.append(p)
    car.waiting = still_waiting

    car.direction = resolve_look_direction(car, max_capacity)
    # only runs if elevator has capacity for more passengers and there are passengers waiting for the elevator
    if len(car.onboard) < max_capacity and car.waiting:
        # creates candidate list by sorting waiting passengers list by request_time and filters only those passengers whose source == current floor of elevator
        candidates = sorted(
            [p for p in car.waiting if p.source == car.floor],
            key=lambda p: p.request_time,
        )
        boarded_ids = set()
        # For each candidate waiting passenger, 
        for p in candidates:
            # Elevator must have capacity 
            if len(car.onboard) >= max_capacity:
                break
            trip_dir = 1 if p.dest > p.source else -1
            # If elevator is idle then set it its direction to be direction of first waiting passengers trip
            if car.direction == 0:
                car.direction = trip_dir
            # If elevator is moving in same direction as new passengers trip, then pick up passenger and mark them as onboard
            if trip_dir == car.direction:
                p.pickup_time = tick
                p.status = "onboard"
                car.onboard.append(p)
                boarded_ids.add(p.id)
        # Remove passengers who boarded from the waiting list 
        if boarded_ids:
            car.waiting = [p for p in car.waiting if p.id not in boarded_ids]
        car.direction = resolve_look_direction(car, max_capacity)


def move_car_one_floor(car: ElevatorCar, num_floors: int) -> None:
    if car.direction == 0:
        return
    # Move car one floor
    nxt = car.floor + car.direction
    # Check for edge case i.e. car shouldnt be at the top most / bottom most floor
    if 1 <= nxt <= num_floors:
        car.floor = nxt
        car.total_floors_moved += 1
    # If car is at the top or bottom floor, set direction to idle
    else:
        car.direction = 0

# used by nearest_eta and zone_express algorithms to estimate the cost of assigning a new passenger request to a specific elevator car. 
# It simulates the elevator's operation with and without the new request, calculating the total time taken for all passengers and the marginal delay introduced by the new request. 
# The function also considers fairness by penalizing elevators that have been waiting too long or have many waiting passengers.
# Car with lowest cost will win the assignment of a new passenger
def estimate_look_cost(
    car: ElevatorCar,
    req: ElevatorRequest,
    current_time: int,
    num_floors: int,
    max_capacity: int,
    fairness_weight: float, #Used to balance efficiency and fairness 
) -> float: #Return type hint 
    # Runs a simulation of the elevator's operation with and without the new request, calculating the total time taken for all passengers and the marginal delay introduced by the new request.
    def sim_car(sim: ElevatorCar, target_id: Optional[str]) -> Tuple[int, int]: # Nested helper function to run a quick what-if simulation
        tracked = list(sim.onboard) + list(sim.waiting)
        if not tracked:
            return (0, 0)
        t = current_time
        limit = current_time + num_floors * 6 + 50 # Sets a time limit for the simulation to prevent infinite loops
        while t <= limit:
            process_car_at_tick(sim, t, max_capacity)
            if not sim.onboard and not sim.waiting:
                break
            move_car_one_floor(sim, num_floors)
            t += 1
        target_total = limit - current_time
        other_sum = 0
        for p in tracked:
            total = (p.dropoff_time if p.dropoff_time is not None else t) - p.request_time #Calculate total time for each passenger from request to dropoff
            if p.id == target_id:
                target_total = total
            else:
                other_sum += total
        return (target_total, other_sum)

    _, baseline_sum = sim_car(car.clone(), None) #Simulates the car without new passengerrequest to get a baseline_sum
    with_req = car.clone()
    # Add new passenger to waiting list of a car
    with_req.waiting.append(
        PassengerState(
            id=req.id,
            request_time=req.time,
            source=req.source,
            dest=req.dest,
            assigned_elevator_id=car.id,
        )
    )
    new_total, other_sum = sim_car(with_req, req.id) # Run Sim car with new request
    marginal_delay = max(0, other_sum - baseline_sum) # Diff between the total time of all passengers with and without the new request
    max_wait = max((current_time - p.request_time for p in car.waiting), default=0) # Get the longest waiting passnger time in current cars wait list
    fairness_penalty = fairness_weight * (max_wait * 0.6 + len(car.waiting) * 4) # fairness penalty based on the longest waiting passenger and the number of waiting passengers, scaled by the fairness weight
    return new_total + marginal_delay * (1 - fairness_weight * 0.35) + fairness_penalty # Return total estimated cost of assigning the new request to this elevator, considering both efficiency and fairness.

#Used for express elevators to determine which floors they can serve
def build_elevator_bank(
    num_elevators: int,
    num_floors: int,
    algorithm: str,
    express_enabled: bool,
) -> Tuple[List[ElevatorCar], int]:
    cutoff = max(2, math.ceil(num_floors * 0.5)) # ex - floor 28 in a 55 floor building. This is the cutoff for express elevators to serve upper floors only.
    express_count = max(1, num_elevators // 3) if (express_enabled and num_elevators >= 2) else 0 # 1/4 cars or 2/6 cars marked as express
    local_count = num_elevators - express_count # non express elevator count

    cars: List[ElevatorCar] = []
    for i in range(num_elevators):
        is_express = i >= local_count
        zone_range: Optional[Tuple[int, int]] = None
        # only for zone_express algo, it assigns a specific range of floors to each elevator car, 
        # ensuring that express elevators serve only the upper floors while local elevators serve the lower floors.
        if algorithm == "zone_express":
            if is_express:
                zone_range = (cutoff, num_floors) # floor 28...55 only
            # Splits floor 1... cutoff-1 into equal zone_range bands across the local cars 
            else:
                local_top = max(2, cutoff - 1) if express_enabled else num_floors # if express_enabled, then local_top = 27 else local_top = 55
                span = max(1, math.ceil((local_top - 1) / max(1, local_count))) # local_top -1 = 26 floors / local_count = 3, span = 9 floors per local elevator
                z_start = min(local_top, 1 + i * span) # local elevator 1 = 1, local elevator 2 = 10, local elevator 3 = 19
                z_end = local_top if i == local_count - 1 else min(local_top, z_start + span - 1) # local elevator 1 = 9, local elevator 2 = 18, local elevator 3 = 27
                zone_range = (z_start, max(z_start, z_end)) # local elevator 1 = (1,9), local elevator 2 = (10,18), local elevator 3 = (19,27)
        cars.append(ElevatorCar(id=i + 1, floor=1, is_express=is_express, zone_range=zone_range)) # Add elevator to cars 
    return cars, cutoff

# Local cars can serve all floors, 
# while express cars can only serve the lobby (floor 1) and upper floors (>= cutoff). 
# This function checks if a given elevator car can serve a passenger request based on its source and destination floors.
def can_serve(car: ElevatorCar, src: int, dst: int, cutoff: int) -> bool:
    if not car.is_express:
        return True
    return (src == 1 or src >= cutoff) and (dst == 1 or dst >= cutoff)


def run_simulation(
    requests: List[ElevatorRequest],
    num_elevators: int = 4,
    num_floors: int = 55,
    max_capacity: int = 8,
    algorithm: str = "nearest_eta",
    express_enabled: bool = False,
    fairness_weight: float = 0.25,
    output_log_path: Optional[Path] = None,
) -> Tuple[List[PassengerState], List[List[int]]]:
    sorted_reqs = sorted(requests, key=lambda r: r.time) #sort requests by time to ensure they are processed in chronological order
    cars, cutoff = build_elevator_bank(num_elevators, num_floors, algorithm, express_enabled) # get elevator cars and cutoff floor for express elevators
    passengers: List[PassengerState] = []
    positions_log: List[List[int]] = []

    rr_idx = 0 # round robin index for round robin algorithm
    next_idx = 0 # index to track the next request to be processed
    t = 0 # simulation time tick counter
    max_req_time = sorted_reqs[-1].time if sorted_reqs else 0 # maximum request time
    max_ticks = max(500, max_req_time + (len(sorted_reqs) + 2) * num_floors * 2) # maximum simulation ticks to prevent infinite loops

    while t <= max_ticks:
        while next_idx < len(sorted_reqs) and sorted_reqs[next_idx].time <= t: # Extra check to ensure we only process requests that are due at the current tick. Never peep ahead
            req = sorted_reqs[next_idx]
            next_idx += 1

            eligible = [c for c in cars if can_serve(c, req.source, req.dest, cutoff)] or cars # filter eligible elevators that can serve this request based on source and destination floors. If none are eligible, fallback to all cars

            if algorithm == "round_robin":
                chosen = eligible[rr_idx % len(eligible)] #Round robin cycles through eligible cars and assigns evenly
                rr_idx += 1
            elif algorithm == "nearest_car":
                req_dir = 0 if req.dest == req.source else (1 if req.dest > req.source else -1) # req_dir -> passenger wants to go up / down
                # nc_score function calculates a score for each eligible elevator car based on its distance from the request's source floor, its current load, and its direction relative to the request's direction. The elevator with the lowest score is chosen to serve the request.
                def nc_score(c: ElevatorCar) -> float:
                    dist = abs(c.floor - req.source) # distance from elevator to passenger source floor
                    load = (len(c.onboard) + len(c.waiting)) / max(1, max_capacity) # load factor based on current onboard and waiting passengers
                    if c.direction == 0 or (c.direction == req_dir and (req.source - c.floor) * c.direction >= 0): # If elevator is idle or moving in the same direction as the request and is on the way to the source floor, no penalty is applied.
                        dir_pen = 0.0
                    elif c.direction != req_dir:
                        dir_pen = num_floors * 0.6
                    else:
                        dir_pen = num_floors * 1.1
                    full_pen = num_floors * 0.8 if len(c.onboard) >= max_capacity else 0.0 # elevator is full capacity so add a penalty
                    return dist + dir_pen + full_pen + load * 8.0
                chosen = min(eligible, key=nc_score) # Select the elevator with the lowest score based on distance, load, direction, and capacity penalties. This runs a loop across each elevator
            elif algorithm == "zone_express":
                # Eligibility criteria for marking trip as express 
                # destination >=cutoff, or source >= cutoff or source >= cutoff and destination >= cutoff
                is_exp_trip = express_enabled and (
                    (req.source == 1 and req.dest >= cutoff)
                    or (req.dest == 1 and req.source >= cutoff)
                    or (req.source >= cutoff and req.dest >= cutoff)
                )
                target_fl = req.dest if req.source == 1 else req.source
                # If the trip is an express trip and there are eligible express elevators, filter the eligible elevators to only include those that are express.
                if is_exp_trip and any(c.is_express for c in eligible):
                    pool = [c for c in eligible if c.is_express]
                # If the trip is not an express trip, filter the eligible elevators to only include those that are not express and can serve the target floor based on their zone range. If no such elevators are found, fallback to all non-express elevators or all eligible elevators.
                else:
                    matched = [
                        c for c in eligible
                        if not c.is_express and c.zone_range and c.zone_range[0] <= target_fl <= c.zone_range[1]
                    ]
                    pool = matched or [c for c in eligible if not c.is_express] or eligible
                # chosen will be the one with the lowest estimated cost based on the estimate_look_cost function, which simulates the elevator's operation with and without the new request.
                chosen = min(
                    pool,
                    key=lambda c: estimate_look_cost(c, req, t, num_floors, max_capacity, fairness_weight),
                )
            # nearest_eta default algorithm, which selects the elevator with the lowest estimated cost based on the estimate_look_cost function.
            else:
                chosen = min(
                    eligible,
                    key=lambda c: estimate_look_cost(c, req, t, num_floors, max_capacity, fairness_weight),
                )
            # Create a new PassengerState for the request and assign it to the chosen elevator
            pax = PassengerState(
                id=req.id,
                request_time=req.time,
                source=req.source,
                dest=req.dest,
                assigned_elevator_id=chosen.id,
            )
            chosen.waiting.append(pax) # Add the new passenger to the waiting list of the chosen elevator
            passengers.append(pax) # Add the new passenger to the global passengers list for tracking

        for car in cars:
            process_car_at_tick(car, t, max_capacity)

        positions_log.append([t] + [c.floor for c in cars])
        # outer loop exit condition
        if next_idx >= len(sorted_reqs) and not any(c.onboard or c.waiting for c in cars):
            break

        for car in cars:
            move_car_one_floor(car, num_floors)
        t += 1
    # write final output to csv
    if output_log_path is not None:
        output_log_path.parent.mkdir(parents=True, exist_ok=True)
        # newline="" prevents double blank lines on Windows
        with output_log_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["time"] + [f"elevator_{i + 1}" for i in range(num_elevators)])
            writer.writerows(positions_log)

    return passengers, positions_log


def print_summary(passengers: List[PassengerState], total_ticks: int) -> None:
    completed = [p for p in passengers if p.pickup_time is not None and p.dropoff_time is not None]
    waits = [p.pickup_time - p.request_time for p in completed]  # type: ignore[operator]
    totals = [p.dropoff_time - p.request_time for p in completed]  # type: ignore[operator]

    print(f"Completed passengers: {len(completed)}/{len(passengers)} in {total_ticks} ticks")
    if completed:
        print(f"Wait Time  -> min: {min(waits)}, max: {max(waits)}, avg: {statistics.mean(waits):.2f}")
        print(f"Total Time -> min: {min(totals)}, max: {max(totals)}, avg: {statistics.mean(totals):.2f}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Destination Dispatch Elevator Simulator")
    parser.add_argument("--input", type=Path, required=True, help="Path to requests CSV")
    parser.add_argument("--output-log", type=Path, default=Path("elevator_positions.csv"), help="Output positions log CSV")
    parser.add_argument("--elevators", type=int, default=4, help="Number of elevators (1-10)")
    parser.add_argument("--floors", type=int, default=55, help="Number of floors")
    parser.add_argument("--capacity", type=int, default=8, help="Max passengers per elevator")
    parser.add_argument(
        "--algorithm",
        choices=["nearest_eta", "zone_express", "nearest_car", "round_robin"],
        default="nearest_eta",
    )
    parser.add_argument("--express", action="store_true", help="Enable express upper-zone cars")
    parser.add_argument("--fairness", type=float, default=0.25, help="Fairness weight (0.0-1.0)")
    args = parser.parse_args()

    requests = parse_requests_csv(args.input, args.floors)
    passengers, log_rows = run_simulation(
        requests=requests,
        num_elevators=args.elevators,
        num_floors=args.floors,
        max_capacity=args.capacity,
        algorithm=args.algorithm,
        express_enabled=args.express,
        fairness_weight=args.fairness,
        output_log_path=args.output_log,
    )
    print_summary(passengers, len(log_rows))
    print(f"Positions log written to: {args.output_log.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
