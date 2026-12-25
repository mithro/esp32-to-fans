"""Host tests of the fan control core against a model of the converters."""

from conftest import K, Sim


def keep_alive(sim: Sim, ms: int) -> None:
    """Run, writing to the device once a second as the ESP32 would."""
    while ms > 0:
        sim.write16(K["FANCTL_REG_HOST_TIMEOUT"], sim.read16(K["FANCTL_REG_HOST_TIMEOUT"]))
        step = min(ms, 1000)
        sim.run(step)
        ms -= step


def test_boot_ramps_every_fan_to_12v_without_overshoot():
    sim = Sim()
    sim.run(50)
    assert all(c.v_fan < 2.0 for c in sim.ch), "the ramp takes 600 ms; nothing is near 12 V after 50 ms"
    sim.run(1500)
    for n, c in enumerate(sim.ch):
        assert 11.0 < c.v_fan <= 12.0
        assert c.peak_v <= 12.0
        assert sim.flags(n) & K["FANCTL_FLAG_FULL_ON"]
        assert sim.flags(n) & K["FANCTL_FLAG_SETTLED"]
        assert not sim.flags(n) & K["FANCTL_FAULT_MASK"]


def test_reads_back_voltage_and_current():
    sim = Sim()
    sim.set_mv(0, 6000)
    keep_alive(sim, 2000)
    assert abs(sim.read16(sim.chreg(0, "VOLTAGE")) - sim.ch[0].v_fan * 1000) < 60
    assert abs(sim.read16(sim.chreg(0, "CURRENT")) - sim.ch[0].i_fan * 1000) < 10
    assert abs(sim.read16(K["FANCTL_REG_VIN"]) - 12000) < 60
    assert sim.read8(K["FANCTL_REG_ID"]) == K["FANCTL_ID"]


def test_regulates_each_setpoint_across_the_fan():
    for mv in (4000, 6000, 9000, 11000):
        for load in (200.0, 20.0):  # the 0.06 A fan and the 0.6 A fan
            sim = Sim(loads=(load,) * 4)
            sim.set_mv(1, mv)
            keep_alive(sim, 2500)
            assert abs(sim.ch[1].v_fan * 1000 - mv) < 100, (mv, load, sim.ch[1].v_fan)
            assert sim.flags(1) & K["FANCTL_FLAG_SETTLED"]


def test_setpoint_steps_do_not_overshoot():
    sim = Sim()
    sim.set_mv(2, 5000)
    keep_alive(sim, 2000)
    sim.ch[2].peak_v = 0.0
    sim.set_mv(2, 9000)
    keep_alive(sim, 2000)
    assert abs(sim.ch[2].v_fan - 9.0) < 0.1
    assert sim.ch[2].peak_v < 9.0 * 1.03
    sim.set_mv(2, 5000)
    keep_alive(sim, 2000)
    assert abs(sim.ch[2].v_fan - 5.0) < 0.1


def test_load_step_is_held():
    sim = Sim(loads=(40.0,) * 4)
    sim.set_mv(0, 6000)
    keep_alive(sim, 2000)
    sim.ch[0].load = 20.0
    keep_alive(sim, 500)
    assert abs(sim.ch[0].v_fan - 6.0) < 0.1


def test_setpoint_below_the_minimum_means_off():
    sim = Sim()
    sim.set_mv(3, 1000)
    keep_alive(sim, 1500)
    assert sim.duty[3] == 0
    assert sim.ch[3].v_fan < 0.5
    assert not sim.flags(3) & K["FANCTL_FLAG_ON"]


def test_missing_fan_is_flagged_and_not_a_fault():
    sim = Sim(loads=(None, 20.0, 20.0, 20.0))
    sim.set_mv(0, 6000)
    keep_alive(sim, 3000)
    assert sim.flags(0) & K["FANCTL_FLAG_NO_LOAD"]
    assert not sim.flags(0) & K["FANCTL_FAULT_MASK"]
    assert not sim.flags(1) & K["FANCTL_FLAG_NO_LOAD"]


def test_smallest_fan_at_low_voltage_is_not_called_missing():
    sim = Sim(loads=(200.0,) * 4)  # 0.06 A at 12 V
    sim.set_mv(0, 4000)  # 20 mA
    keep_alive(sim, 3000)
    assert not sim.flags(0) & K["FANCTL_FLAG_NO_LOAD"]


def test_shorted_header_trips_within_a_millisecond_and_latches():
    sim = Sim()
    keep_alive(sim, 1500)
    sim.ch[1].load = 0.05
    t0 = sim.ms * 1000
    sim.run(2)
    assert sim.flags(1) & K["FANCTL_FAULT_SHORT"]
    assert sim.off_at_us - t0 <= 1000
    assert sim.duty[1] == 0
    keep_alive(sim, 500)
    assert sim.duty[1] == 0, "the fault latches"
    assert sim.status() & K["FANCTL_STATUS_ANY_FAULT"]
    assert not sim.flags(0) & K["FANCTL_FAULT_MASK"], "the other channels keep running"
    assert sim.ch[0].v_fan > 11.0


def run_watching_duty(sim: Sim, n: int, ms: int) -> tuple[int, int | None]:
    """Run, returning the highest duty channel n was given and the millisecond its fault appeared."""
    peak, fault_at = 0, None
    for t in range(ms):
        sim.run(1)
        peak = max(peak, sim.duty[n])
        if fault_at is None and sim.flags(n) & K["FANCTL_FAULT_MASK"]:
            fault_at = t + 1
    return peak, fault_at


def short_a_running_channel(mv: int, ohm: float):
    sim = Sim()
    sim.set_mv(0, mv)
    keep_alive(sim, 1500)
    sim.ch[0].short_to_ground, sim.ch[0].short_ohm, sim.ch[0].peak_i_l = True, ohm, 0.0
    peak, fault_at = run_watching_duty(sim, 0, 100)  # from the very first tick after the short
    return sim, peak, fault_at


def test_short_to_board_ground_on_a_running_channel_is_cut_before_the_next_tick():
    for mv in (6000, 12000):  # regulating, and with the switch held on
        sim, peak, fault_at = short_a_running_channel(mv, 0.05)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], mv
        assert fault_at <= 10, (mv, fault_at)
        assert peak <= 150, (mv, peak)
        # The duty from before the short lasts one ADC scan, not a
        # millisecond.  Even so the inductor current climbs at 12 V / 68 uH
        # until it is cut: the model shows several amps, where a whole
        # millisecond gave 16 A and 31 A.  Only hardware could do better.
        print(mv, "mV: peak inductor current", round(sim.ch[0].peak_i_l, 1), "A")
        assert sim.ch[0].peak_i_l < 8.0, (mv, sim.ch[0].peak_i_l)
        assert sim.duty[0] == 0


def test_dead_short_trips():
    # An output that reads zero: the check must not depend on rounding.
    for ohm in (0.001, 0.01):
        sim = Sim()
        sim.ch[0].short_to_ground, sim.ch[0].short_ohm = True, ohm
        peak, fault_at = run_watching_duty(sim, 0, 400)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], ohm
        assert peak <= 100, (ohm, peak)


def test_partial_short_past_the_shunt_trips():
    # Enough resistance to leave some voltage, far too little to be a fan.
    for ohm in (0.35, 0.5, 1.0):
        sim = Sim()
        sim.ch[0].short_to_ground, sim.ch[0].short_ohm = True, ohm
        run_watching_duty(sim, 0, 1500)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], ohm
        sim, _, fault_at = short_a_running_channel(6000, ohm)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], ohm
        assert fault_at <= 60, (ohm, fault_at)


def test_wrong_input_reading_does_not_stop_the_fans():
    sim = Sim()
    keep_alive(sim, 1500)
    real = sim.vin
    import conftest

    # The converters still see 12 V, but the input's ADC channel reads zero.
    original = conftest.adc
    sim.vin_reading = 0.0
    try:
        conftest.adc = lambda v: 0 if v == real / 4 else original(v)
        keep_alive(sim, 500)
    finally:
        conftest.adc = original
    assert all(c.v_fan > 11.0 for c in sim.ch)
    assert not any(sim.flags(n) & K["FANCTL_FAULT_MASK"] for n in range(4))


def test_short_to_board_ground_at_power_up_never_gets_much_duty():
    sim = Sim()
    sim.ch[0].short_to_ground = True
    peak, fault_at = run_watching_duty(sim, 0, 400)
    assert sim.flags(0) & K["FANCTL_FAULT_SHORT"]
    assert peak <= 150
    assert not sim.flags(1) & K["FANCTL_FAULT_MASK"]


def test_input_dip_is_not_a_short():
    sim = Sim()
    keep_alive(sim, 1500)
    for vin, ms in ((5.0, 30), (3.0, 25), (12.0, 1500)):
        sim.vin = vin
        sim.run(ms)
    for n in range(4):
        assert not sim.flags(n) & K["FANCTL_FAULT_MASK"]
        assert sim.ch[n].v_fan > 11.0


def test_boot_on_a_low_supply_runs_the_fans_on_what_there_is():
    sim = Sim(vin=6.0)
    sim.run(2000)
    assert sim.status() & K["FANCTL_STATUS_VIN_LOW"]
    for n in range(4):
        assert not sim.flags(n) & K["FANCTL_FAULT_MASK"]
        assert sim.ch[n].v_fan > 5.0


def test_restart_with_a_charged_output_does_not_let_it_fall():
    sim = Sim()
    sim.set_mv(0, 8000)
    keep_alive(sim, 2000)
    sim.set_mv(0, 0)
    sim.run(1)
    sim.set_mv(0, 8000)
    low = 99.0
    for _ in range(200):
        sim.run(1)
        low = min(low, sim.ch[0].v_fan)
    # A millisecond off costs about 3 V into this load (110 uF, 20 ohm); the
    # restart must not cost more.  Starting the duty from zero took it to 1 V.
    assert low > 4.5
    assert not sim.flags(0) & K["FANCTL_FAULT_MASK"]


def test_ten_milliamps_at_three_volts_is_still_a_fan():
    sim = Sim(loads=(300.0,) * 4)
    sim.set_mv(0, 3000)
    keep_alive(sim, 3000)
    assert not sim.flags(0) & K["FANCTL_FLAG_NO_LOAD"]


def test_fault_clears_only_when_told_and_restarts_with_a_ramp():
    sim = Sim()
    keep_alive(sim, 1500)
    sim.ch[2].load = 0.05
    sim.run(5)
    sim.ch[2].load = 20.0
    keep_alive(sim, 1000)
    assert sim.flags(2) & K["FANCTL_FAULT_SHORT"]
    sim.write8(K["FANCTL_REG_CLEAR"], 1 << 2)
    sim.run(50)
    assert sim.ch[2].v_fan < 3.0, "it ramps again"
    keep_alive(sim, 1500)
    assert sim.ch[2].v_fan > 11.0
    assert not sim.status() & K["FANCTL_STATUS_ANY_FAULT"]


def test_sustained_overload_switches_the_channel_off():
    sim = Sim(loads=(13.0, 20.0, 20.0, 20.0))  # about 0.9 A at 12 V
    keep_alive(sim, 1500)
    assert not sim.flags(0) & K["FANCTL_FAULT_MASK"], "not yet: the limit is for a sustained overload"
    keep_alive(sim, 3000)
    assert sim.flags(0) & K["FANCTL_FAULT_OVERLOAD"]
    assert sim.duty[0] == 0


def test_low_input_is_flagged():
    sim = Sim(vin=9.5)
    sim.run(100)
    assert sim.status() & K["FANCTL_STATUS_VIN_LOW"]
    sim.vin = 12.0
    sim.run(100)
    assert not sim.status() & K["FANCTL_STATUS_VIN_LOW"]


def test_silent_host_sends_every_fan_to_12v():
    sim = Sim()
    for n in range(4):
        sim.set_mv(n, 5000)
    sim.run(3000)
    assert all(abs(c.v_fan - 5.0) < 0.1 for c in sim.ch)
    sim.run(9000)  # more than ten seconds since the last write
    assert sim.status() & K["FANCTL_STATUS_HOST_TIMEOUT"]
    assert all(c.v_fan > 11.0 for c in sim.ch)
    sim.set_mv(0, 5000)  # the host is back
    assert not sim.status() & K["FANCTL_STATUS_HOST_TIMEOUT"]
    keep_alive(sim, 2000)
    assert all(abs(c.v_fan - 5.0) < 0.1 for c in sim.ch)


def test_host_timeout_can_be_disabled():
    sim = Sim()
    sim.write16(K["FANCTL_REG_HOST_TIMEOUT"], 0)
    sim.set_mv(0, 5000)
    sim.run(15000)
    assert not sim.status() & K["FANCTL_STATUS_HOST_TIMEOUT"]
    assert abs(sim.ch[0].v_fan - 5.0) < 0.1


def test_watchdog_reset_is_reported():
    assert Sim(watchdog_reset=True).status() & K["FANCTL_STATUS_WATCHDOG_RESET"]
    assert not Sim().status() & K["FANCTL_STATUS_WATCHDOG_RESET"]


def test_sixteen_bit_registers_read_consistently():
    sim = Sim()
    sim.set_mv(0, 0x1234)
    assert sim.read16(sim.chreg(0, "SETPOINT")) == 0x1234
    lo = sim.read8(sim.chreg(0, "SETPOINT"))
    sim.set_mv(0, 0x2B00)  # changes between the two byte reads
    assert lo | (sim.read8(sim.chreg(0, "SETPOINT") + 1) << 8) == 0x1234
    assert sim.read8(0xF0) == 0, "unknown registers read as zero"
    sim.write8(0xF0, 0xFF)  # and ignore writes


def test_conversions_hold_at_full_scale():
    from conftest import LIB

    assert LIB.fanctl_adc_to_ma(4095) == 4095 * 3300 * 1000 // (4096 * 470)  # 7019 mA: no 32-bit overflow
    assert LIB.fanctl_adc_to_mv(4095) == 4095 * 3300 * 4 // 4096
    assert LIB.fanctl_adc_to_ma(0) == 0


def test_empty_slot_with_a_jumper_measures_and_never_faults():
    sim = Sim(loads=(20.0, 100.0, None, 20.0))
    for n in (0, 1, 2):
        sim.fitted[n], sim.ch[n].jumper = False, True
    sim.set_mv(0, 5000)
    keep_alive(sim, 3000)
    for n, r in ((0, 20.0), (1, 100.0)):
        amps = 12.0 / (r + 0.47)
        assert abs(sim.read16(sim.chreg(n, "CURRENT")) - amps * 1000) < 10
        assert abs(sim.read16(sim.chreg(n, "VOLTAGE")) - amps * r * 1000) < 60
        assert sim.flags(n) == 0
    assert sim.flags(2) == K["FANCTL_FLAG_NO_LOAD"], "a missing fan is still seen"
    assert sim.duty[:3] == [0, 0, 0]
    assert sim.flags(3) & K["FANCTL_FLAG_FITTED"] and sim.ch[3].v_fan > 11.0
    assert not sim.status() & K["FANCTL_STATUS_ANY_FAULT"]


def test_empty_slot_with_nothing_in_it_is_not_a_short_or_a_missing_fan():
    sim = Sim()
    sim.fitted[1] = False
    keep_alive(sim, 3000)
    assert sim.flags(1) == 0 and sim.duty[1] == 0
    assert sim.read16(sim.chreg(1, "VOLTAGE")) == 0


def test_overload_through_a_jumper_is_reported_while_it_lasts():
    sim = Sim(loads=(12.0, 20.0, 20.0, 20.0))  # just under 1 A
    sim.fitted[0], sim.ch[0].jumper = False, True
    keep_alive(sim, 1500)
    assert sim.flags(0) == 0
    keep_alive(sim, 1500)
    assert sim.flags(0) == K["FANCTL_FAULT_OVERLOAD"]
    assert sim.status() & K["FANCTL_STATUS_ANY_FAULT"]
    sim.ch[0].load = 40.0
    keep_alive(sim, 10)
    assert sim.flags(0) == 0
    assert not sim.status() & K["FANCTL_STATUS_ANY_FAULT"]


def test_board_plugged_in_starts_after_the_contacts_settle_and_ramps():
    sim = Sim()
    sim.fitted[0] = False
    keep_alive(sim, 500)
    for _ in range(5):  # bouncing
        sim.fitted[0] = True
        sim.run(5)
        assert sim.duty[0] == 0
        sim.fitted[0] = False
        sim.run(2)
    sim.fitted[0] = True
    sim.run(60)
    assert 0 < sim.ch[0].v_fan < 2.0
    keep_alive(sim, 1500)
    assert sim.ch[0].v_fan > 11.0 and sim.ch[0].peak_v <= 12.0


def test_pulling_a_board_out_stops_its_drive_and_clears_its_fault():
    sim = Sim()
    keep_alive(sim, 1000)
    sim.ch[0].load = 0.05
    sim.run(20)
    assert sim.flags(0) & K["FANCTL_FAULT_SHORT"]
    sim.fitted[0] = sim.fitted[1] = False
    sim.run(1)
    assert sim.duty[:2] == [0, 0], "the drive stops at once"
    sim.run(K["FANCTL_FITTED_MS"])
    assert sim.flags(0) == 0, "and the fault goes once the board is surely out"
    assert not sim.status() & K["FANCTL_STATUS_ANY_FAULT"]
    sim.ch[0].load, sim.fitted[0] = 20.0, True
    keep_alive(sim, 1500)
    assert sim.ch[0].v_fan > 11.0


def test_brief_loss_of_the_detect_contact_keeps_a_latched_fault():
    """Whatever the contact does for less than FANCTL_FITTED_MS, a shorted
    channel stays off until the host clears it."""
    for gap in (1, 5, 15, K["FANCTL_FITTED_MS"] - 1):
        sim = Sim()
        keep_alive(sim, 1000)
        sim.ch[0].load = 0.05
        sim.run(50)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"]
        sim.fitted[0] = False
        sim.run(gap)
        assert sim.duty[0] == 0
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"]
        assert sim.status() & K["FANCTL_STATUS_ANY_FAULT"]
        sim.fitted[0], sim.ch[0].load = True, 20.0
        keep_alive(sim, 1500)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], gap
        assert sim.ch[0].v_fan < 0.5
        sim.write8(K["FANCTL_REG_CLEAR"], 1)
        keep_alive(sim, 1500)
        assert sim.ch[0].v_fan > 11.0


def test_breaks_in_the_detect_contact_do_not_add_up():
    """Each break is far shorter than FANCTL_FITTED_MS, but together they are
    longer: the time away starts again whenever the board is seen."""
    gap, breaks = 5, 10
    assert gap < K["FANCTL_FITTED_MS"] < gap * breaks
    sim = Sim()
    keep_alive(sim, 1000)
    sim.ch[0].load = 0.05
    sim.run(50)
    assert sim.flags(0) & K["FANCTL_FAULT_SHORT"]
    for n in range(breaks):
        sim.fitted[0] = False
        sim.run(gap)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], n
        sim.fitted[0] = True
        sim.run(gap)
        assert sim.flags(0) & K["FANCTL_FAULT_SHORT"], n
        assert sim.duty[0] == 0


def test_bouncing_detect_contact_never_drives():
    """15 ms of contact, over and over, whether the board is going in or
    already running: no drive until it has stayed put."""
    for running in (False, True):
        sim = Sim()
        sim.fitted[0] = running
        sim.run(1000)
        for _ in range(6):
            sim.fitted[0] = False
            sim.run(2)
            assert sim.duty[0] == 0
            sim.fitted[0] = True
            for _ in range(15):
                sim.run(1)
                assert sim.duty[0] == 0
        sim.run(1000)
        assert sim.ch[0].v_fan > 11.0


def test_short_on_a_jumpered_slot_does_not_latch():
    """Nothing here can switch the fan off, so nothing may claim to have: the
    overload is reported while it lasts and the short flag stays clear."""
    sim = Sim()
    sim.fitted[0], sim.ch[0].jumper = False, True
    keep_alive(sim, 500)
    sim.ch[0].load = 0.05
    keep_alive(sim, 3000)
    assert not sim.flags(0) & K["FANCTL_FAULT_SHORT"]
    assert sim.flags(0) & K["FANCTL_FAULT_OVERLOAD"]
    sim.ch[0].load = 20.0
    keep_alive(sim, 100)
    assert not sim.flags(0) & K["FANCTL_FAULT_MASK"]
    assert not sim.status() & K["FANCTL_STATUS_ANY_FAULT"]


def test_clearing_does_not_hide_an_overload_that_goes_on():
    sim = Sim(loads=(12.0, 20.0, 20.0, 20.0))
    sim.fitted[0], sim.ch[0].jumper = False, True
    keep_alive(sim, 3000)
    assert sim.flags(0) & K["FANCTL_FAULT_OVERLOAD"]
    sim.write8(K["FANCTL_REG_CLEAR"], 1)
    keep_alive(sim, 100)
    assert sim.flags(0) & K["FANCTL_FAULT_OVERLOAD"]
    assert sim.status() & K["FANCTL_STATUS_ANY_FAULT"]


def test_setpoint_is_kept_for_a_board_fitted_later():
    sim = Sim()
    sim.fitted[1] = False
    sim.run(100)
    sim.set_mv(1, 6000)
    sim.run(500)
    assert sim.duty[1] == 0
    assert sim.read16(sim.chreg(1, "SETPOINT")) == 6000
    sim.fitted[1] = True
    sim.run(1500)
    assert abs(sim.ch[1].v_fan - 6.0) < 0.2
