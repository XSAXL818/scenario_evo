"""Causal 20 Hz longitudinal observations; thresholds are references, not fault verdicts."""
import math

CONFIG = {'ttc_threshold_s': 1.5, 'accel_min_mps2': -4.05, 'accel_max_mps2': 2.40,
          'jerk_max_mps3': 4.13, 'accel_filter_samples': 3}

# RSS (Shalev-Shwartz et al., arXiv:1708.06374 §3.1/§3.3) longitudinal safe distance.
# The four numbers are stated assumptions, not the ego policy's real limits, so a
# negative margin says only that this distance condition is violated under them.
RSS_V1 = {'reaction_time_s': 1.0, 'max_accel_mps2': 4.0,
          'ego_min_brake_mps2': 4.0, 'front_max_brake_mps2': 4.0,
          'note': '假设参数，不是自车真实能力；负余量不代表碰撞或自车有责。'}


def rss_safe_distance(v_ego, v_front, config=None):
    """d_safe = max(0, v_e*rho + a_max*rho^2/2 + (v_e+rho*a_max)^2/(2*b_e) - v_f^2/(2*b_f))."""
    c = config or RSS_V1
    rho, a = c['reaction_time_s'], c['max_accel_mps2']
    b_ego, b_front = c['ego_min_brake_mps2'], c['front_max_brake_mps2']
    response = max(0.0, v_ego) + rho * a
    return max(0.0, max(0.0, v_ego) * rho + 0.5 * a * rho * rho
               + response * response / (2 * b_ego)
               - max(0.0, v_front) ** 2 / (2 * b_front))


def quantile(values, probability):
    values=sorted(values)
    if not values:return None
    index=(len(values)-1)*probability;lo=math.floor(index);hi=math.ceil(index)
    return values[lo]+(values[hi]-values[lo])*(index-lo)


# Lateral comfort and predicted-box overlap. Kept out of CONFIG on purpose: recorded cases pin
# metric_config to CONFIG and validate it by equality, so widening that dict would retroactively
# invalidate history. These are additional measurements, not a change of the longitudinal spec.
LATERAL_V1 = {'lat_accel_max_mps2': 3.0, 'lat_jerk_max_mps3': 1.5,
              'note': 'a_lat = v*omega 由偏航角速度换算；横向 jerk 为其时间导数。'}


def box_overlap_ttc(longitudinal_m, lateral_m, closing_mps, half_length_m, half_width_m):
    """Time until the two boxes overlap, assuming constant closing speed and no lateral drift.

    Unlike the corridor TTC this uses the real lateral half widths, so a car that is laterally
    close but not strictly inside the ego's corridor still yields a prediction (that is exactly
    the merging case the corridor model ignores).
    """
    if longitudinal_m is None or lateral_m is None or half_length_m is None or half_width_m is None:
        return None
    if abs(lateral_m) >= half_width_m:
        return None
    if abs(longitudinal_m) <= half_length_m:
        return 0.0  # Boxes already overlap.
    if closing_mps is None or closing_mps <= 0.0:
        return None
    return (abs(longitudinal_m) - half_length_m) / closing_mps


class PerformanceMonitor:
    def __init__(self, dt, config=None, rss=None, lateral=None):
        self.dt, self.config, self.samples = dt, dict(config or CONFIG), []
        self.rss = dict(rss or RSS_V1)
        self.lateral = dict(lateral or LATERAL_V1)
        self.accelerations = []
        self.lat_accelerations = []
        self.previous_yaw_deg = None

    def sample(self, time_s, accel_lon, conflicts, ego_collision=False, any_collision=False,
               ego_speed_mps=None, ego_yaw_deg=None):
        if not math.isfinite(accel_lon):
            raise ValueError('非有限加速度')
        if self.samples and abs(time_s-self.samples[-1]['time_s']-self.dt) > 1e-6:
            raise ValueError('指标时间步不连续')
        self.accelerations.append(accel_lon)
        filtered = sum(self.accelerations[-self.config['accel_filter_samples']:])/min(len(self.accelerations), self.config['accel_filter_samples'])
        jerk = None
        if len(self.accelerations) > self.config['accel_filter_samples']:
            jerk = (filtered-self.samples[-1]['accel_lon_filtered_mps2'])/self.dt
        # Lateral: a_lat = v * omega from the measured yaw rate, then its time derivative.
        lat_accel = lat_jerk = None
        if ego_speed_mps is not None and ego_yaw_deg is not None and self.previous_yaw_deg is not None:
            delta = math.radians(ego_yaw_deg - self.previous_yaw_deg)
            delta = (delta + math.pi) % (2*math.pi) - math.pi  # Unwrap across the +-180 deg seam.
            omega = delta/self.dt
            lat_accel = max(0.0, ego_speed_mps)*omega
            if self.lat_accelerations:
                lat_jerk = (lat_accel-self.lat_accelerations[-1])/self.dt
            self.lat_accelerations.append(lat_accel)
        if ego_yaw_deg is not None:
            self.previous_yaw_deg = ego_yaw_deg
        ttcs = []
        box_ttcs = []
        rss_margins = []
        ego_v = None if ego_speed_mps is None else max(0.0, ego_speed_mps)
        for a in conflicts.values():
            box_ttc = box_overlap_ttc(a['longitudinal_m'], a['lateral_m'], a['closing_speed_mps'],
                                      a.get('projected_half_length_m'), a['combined_half_width_m'])
            if box_ttc is not None:
                box_ttcs.append(box_ttc)
            # Projected rectangles in route frame: conservatively approximate longitudinal corridor.
            if a['longitudinal_m'] > 0 and abs(a['lateral_m']) < a['combined_half_width_m']:
                gap, closing = a['bumper_gap_m'], a['closing_speed_mps']
                if gap <= 0:
                    ttcs.append(0.0)  # Projected overlap, not an actual collision claim.
                elif closing > 0.1:
                    ttcs.append(gap/closing)
                if ego_v is not None and gap > 0:
                    # closing = v_ego - v_front, so the front speed follows from the measurement.
                    front_v = max(0.0, ego_v - closing)
                    rss_margins.append(gap - rss_safe_distance(ego_v, front_v, self.rss))
        ttc = min(ttcs) if ttcs else None
        box_ttc = min(box_ttcs) if box_ttcs else None
        rss_margin = min(rss_margins) if rss_margins else None
        item = {'time_s': round(time_s,4), 'min_longitudinal_ttc_s': ttc,
                'min_box_ttc_s': box_ttc,
                'box_overlap_predicted': box_ttc is not None,
                'ttc_state': 'predicted_conflict' if ttc is not None else 'no_predicted_longitudinal_conflict',
                'ttc_below_threshold': ttc is not None and ttc <= self.config['ttc_threshold_s'],
                'min_rss_margin_m': None if rss_margin is None else round(rss_margin,6),
                'rss_violated': rss_margin is not None and rss_margin < 0,
                'accel_lon_raw_mps2': accel_lon, 'accel_lon_filtered_mps2': filtered, 'jerk_lon_mps3': jerk,
                'lat_accel_mps2': None if lat_accel is None else round(lat_accel, 6),
                'lat_jerk_mps3': None if lat_jerk is None else round(lat_jerk, 6),
                'lat_accel_exceeded': lat_accel is not None and abs(lat_accel) > self.lateral['lat_accel_max_mps2'],
                'lat_jerk_exceeded': lat_jerk is not None and abs(lat_jerk) > self.lateral['lat_jerk_max_mps3'],
                'accel_exceeded': not self.config['accel_min_mps2'] <= filtered <= self.config['accel_max_mps2'],
                'jerk_exceeded': jerk is not None and abs(jerk) > self.config['jerk_max_mps3'],
                'ego_collision': bool(ego_collision), 'any_collision': bool(any_collision)}
        self.samples.append(item)
        return item

    def summary(self, window_s=None, start_s=None):
        rows = self.samples
        if not rows:
            return {'status': 'no_samples'}
        if window_s is not None:
            rows = [r for r in rows if r['time_s'] >= rows[-1]['time_s']-window_s-1e-6]
        if start_s is not None:
            rows = [r for r in rows if r['time_s']>=start_s-1e-6]
        if not rows:return {'status':'no_samples'}
        # Left rectangles: last sample describes current state, no future duration attributed.
        durations = [b['time_s']-a['time_s'] for a,b in zip(rows,rows[1:])]
        exposed = lambda key: sum(dt for r,dt in zip(rows,durations) if r[key])
        ttcs = [r['min_longitudinal_ttc_s'] for r in rows if r['min_longitudinal_ttc_s'] is not None]
        rss_margins = [r['min_rss_margin_m'] for r in rows if r.get('min_rss_margin_m') is not None]
        accels = [r['accel_lon_filtered_mps2'] for r in rows]
        jerks = [r['jerk_lon_mps3'] for r in rows if r['jerk_lon_mps3'] is not None]
        box_ttcs = [r['min_box_ttc_s'] for r in rows if r.get('min_box_ttc_s') is not None]
        lat_accels = [r['lat_accel_mps2'] for r in rows if r.get('lat_accel_mps2') is not None]
        lat_jerks = [r['lat_jerk_mps3'] for r in rows if r.get('lat_jerk_mps3') is not None]
        def weighted_rms(key):
            known=[(r[key],duration) for r,duration in zip(rows,durations) if r[key] is not None]
            weight=sum(d for _,d in known)
            return math.sqrt(sum(v*v*d for v,d in known)/weight) if weight else None
        return {'schema': 'longitudinal-performance-v1', 'start_s': rows[0]['time_s'], 'end_s': rows[-1]['time_s'],
                'observed_duration_s': sum(durations), 'sample_count':len(rows),
                'safety': {'min_ttc_s': min(ttcs) if ttcs else None, 'tet_s': exposed('ttc_below_threshold'),
                           'min_box_ttc_s': min(box_ttcs) if box_ttcs else None,
                           'box_overlap_exposure_s': exposed('box_overlap_predicted'),
                           'min_rss_margin_m': min(rss_margins) if rss_margins else None,
                           'rss_violation_exposure_s': exposed('rss_violated'),
                           'rss_assumptions': dict(self.rss),
                           'ego_collision': any(r['ego_collision'] for r in rows), 'any_collision':any(r['any_collision'] for r in rows)},
                'comfort': {'min_accel_mps2':min(accels), 'max_accel_mps2':max(accels),
                            'max_abs_jerk_mps3':max(map(abs,jerks)) if jerks else None,
                            'p95_abs_jerk_mps3':quantile(list(map(abs,jerks)),0.95),
                            'rms_jerk_mps3':weighted_rms('jerk_lon_mps3'),
                            'rms_accel_mps2':weighted_rms('accel_lon_filtered_mps2'),
                            'accel_exposure_s':exposed('accel_exceeded'), 'jerk_exposure_s':exposed('jerk_exceeded'),
                            'jerk_exposure_fraction': (exposed('jerk_exceeded') / sum(durations)
                                                       if sum(durations) else None),
                            'max_abs_lat_accel_mps2': max(map(abs, lat_accels)) if lat_accels else None,
                            'max_abs_lat_jerk_mps3': max(map(abs, lat_jerks)) if lat_jerks else None,
                            'lat_accel_exposure_s': exposed('lat_accel_exceeded'),
                            'lat_jerk_exposure_s': exposed('lat_jerk_exceeded'),
                            'lateral_assumptions': dict(self.lateral)},
                'failure_claim':None}
