-- slot db schema

CREATE DATABASE IF NOT EXISTS `db_slot`;
USE `db_slot`;

CREATE TABLE IF NOT EXISTS `tbl_users` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` VARCHAR(255) NOT NULL,
  -- password hash (werkzeug generate_password_hash)
  `passwd` text NOT NULL,
  `role` enum('user', 'administrator') NOT NULL,
  `points` int NOT NULL,
  `self_points` int NOT NULL,
  `is_first` BOOLEAN DEFAULT TRUE,
  `avatar_path` VARCHAR(255) DEFAULT NULL,
  `update_time` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name_UNIQUE_INDEX` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `tbl_ip` (
    `id` int NOT NULL AUTO_INCREMENT,
    `ip_address` VARCHAR(50) NOT NULL,
    `attempts` int DEFAULT 0,
    PRIMARY KEY (`id`),
    UNIQUE KEY `ip_address_UNIQUE_INDEX` (`ip_address`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- 每个奖品在每个 tier 各有独立库存：
--   某 tier 的库存 > 0 -> 该奖品在这个 tier 里能被抽到
--   某 tier 的库存 = 0 -> 该奖品在这个 tier 里抽不到
-- *_prob 是该 tier 内的相对权重（不需要加起来等于 100）
CREATE TABLE IF NOT EXISTS `tbl_prize` (
    `id` int NOT NULL AUTO_INCREMENT,
    `name` VARCHAR(255) NOT NULL,
    `first_tier_stock` INT NOT NULL DEFAULT 0,
    `second_tier_stock` INT NOT NULL DEFAULT 0,
    `third_tier_stock` INT NOT NULL DEFAULT 0,
    `first_tier_prob` FLOAT NOT NULL DEFAULT 0,
    `second_tier_prob` FLOAT NOT NULL DEFAULT 0,
    `third_tier_prob` FLOAT NOT NULL DEFAULT 0,
    PRIMARY KEY (`id`),
    UNIQUE KEY `name_UNIQUE_INDEX` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS `tbl_records` (
    `id` int NOT NULL AUTO_INCREMENT,
    `from_id` int NOT NULL,
    `to_id` int NOT NULL,
    `prize_id` int NOT NULL,
    `tier` enum('first', 'second', 'third') NOT NULL,
    `create_time` datetime NOT NULL,
    PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;