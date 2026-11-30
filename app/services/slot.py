import random
from datetime import datetime
from zoneinfo import ZoneInfo
from utils.config import *

# tier -> (该 tier 的库存列, 该 tier 的概率列)
# 某个奖品在某个 tier 里 库存 > 0 就能被抽到，= 0 就抽不到
TIER_COLUMNS = {
    'first':  ('first_tier_stock',  'first_tier_prob'),
    'second': ('second_tier_stock', 'second_tier_prob'),
    'third':  ('third_tier_stock',  'third_tier_prob'),
}


class Slot:
    def __init__(self, user_id):
        # 初始化数据库连接
        from app import db_proxy
        self.db_proxy = db_proxy
        self.user_id = user_id

    # ---------- 用户相关 ----------
    def get_users(self):
        sql = "SELECT name FROM tbl_users WHERE id!=%s and role=%s"
        rows = self.db_proxy.run_sql_select(sql, params=(self.user_id, "user",))
        users = [row['name'] for row in rows]
        users.append(RANDOM_USER)
        return users

    def get_random_user(self):
        sql = "SELECT name FROM tbl_users WHERE id!=%s and role=%s"
        rows = self.db_proxy.run_sql_select(sql, params=(self.user_id, "user",))
        users = [row['name'] for row in rows]
        if not users:
            return None
        return random.choice(users)

    def get_points(self):
        sql = "SELECT points FROM tbl_users WHERE id=%s"
        row = self.db_proxy.run_sql_select(sql, params=(self.user_id,), fetch_one=True)
        return row['points']

    def get_avatar_path(self):
        sql = "SELECT avatar_path FROM tbl_users WHERE id=%s"
        row = self.db_proxy.run_sql_select(sql, params=(self.user_id,), fetch_one=True)
        return row['avatar_path']

    def check_points(self, points):
        sql = "SELECT points FROM tbl_users WHERE id =%s"
        row = self.db_proxy.run_sql_select(sql, params=(self.user_id,), fetch_one=True)
        if row['points'] < points:
            return False
        return True

    def update_points(self, points):
        sql = "UPDATE tbl_users SET points = points -%s WHERE id = %s"
        self.db_proxy.run_sql_update(sql, params=(points, self.user_id))

    # ---------- 抽奖相关 ----------
    def get_prize(self, tier, user_name):
        """
        从指定 tier 里按概率抽一个奖品（只从该 tier 库存 > 0 的奖品里抽）
        :param tier: 'first' / 'second' / 'third'
        :param user_name: 奖品的接收者（用于 TALENTS 的限制）
        :return: 奖品 dict；该 tier 没有库存时返回 None
        """
        if tier not in TIER_COLUMNS:
            return None
        stock_col, prob_col = TIER_COLUMNS[tier]  # 来自白名单，可安全拼进 SQL

        sql = f"SELECT id, name, {prob_col} FROM tbl_prize WHERE {stock_col} > 0"
        rows = self.db_proxy.run_sql_select(sql)
        if not rows:
            return None

        # TALENTS 在 first 档抽不到大奖
        if tier == 'first' and user_name in TALENTS:
            rows = [r for r in rows if r['name'] not in T1_REWARDS]
            if not rows:
                return self._get_fallback_prize()

        return self._pick_prize_by_probability(rows, prob_col)

    def _get_fallback_prize(self):
        """TALENTS 没得抽时的保底奖品（不扣库存）。T1_LIST 里的名字必须存在于 tbl_prize。"""
        name = random.choice(T1_LIST)
        row = self.db_proxy.run_sql_select(
            "SELECT id, name FROM tbl_prize WHERE name=%s", params=(name,), fetch_one=True)
        if not row:
            return None
        row['fallback'] = True
        return row

    def _take_stock(self, prize_id, tier):
        """原子地把该 tier 的库存 -1；库存已被别人抢光则返回 False"""
        stock_col, _ = TIER_COLUMNS[tier]
        sql = f"UPDATE tbl_prize SET {stock_col} = {stock_col} - 1 WHERE id = %s AND {stock_col} > 0"
        return self.db_proxy.run_sql_update(sql, params=(prize_id,)) > 0

    def draw_prize(self, tier, user_name):
        """
        抽奖 + 扣该 tier 库存。
        如果抽中的奖刚好被别人抢走最后一个，就重新抽（最多 3 次）。
        :return: 奖品 dict；没有可抽的奖品时返回 None
        """
        for _ in range(3):
            prize = self.get_prize(tier, user_name)
            if not prize:
                return None
            if prize.get('fallback') or self._take_stock(prize['id'], tier):
                return prize
        return None

    def _pick_prize_by_probability(self, prizes, prob_field):
        # 确保概率都是 float 类型（空值当 0）
        probs = [float(p[prob_field] or 0) for p in prizes]
        total = sum(probs)

        # 生成一个 0 到 total 之间的随机数
        r = random.uniform(0, total)
        cumulative = 0

        for prize, prob in zip(prizes, probs):
            cumulative += prob
            if r <= cumulative:
                return prize

        # 理论上不会走到这里，但为了安全兜底
        return prizes[-1]

    # ---------- 记录 ----------
    def update_record(self, selected_user, selected_tier, prize_id):
        sql = "SELECT id FROM tbl_users WHERE name =%s"
        row = self.db_proxy.run_sql_select(sql, params=(selected_user,), fetch_one=True)
        pacific_time = datetime.now(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M:%S")
        sql = "INSERT INTO tbl_records (from_id, to_id, prize_id, tier, create_time) VALUES (%s, %s, %s, %s, %s)"
        self.db_proxy.run_sql_update(sql, params=(self.user_id, row['id'], prize_id, selected_tier, pacific_time))
        