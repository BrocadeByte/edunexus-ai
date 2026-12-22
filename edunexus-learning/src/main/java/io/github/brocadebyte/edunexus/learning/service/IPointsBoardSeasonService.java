package io.github.brocadebyte.edunexus.learning.service;

import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.learning.domain.po.PointsBoardSeason;

import java.time.LocalDateTime;

/**
 * <p>
 *  服务类
 * </p>
 *
 * @author 虎哥
 */
public interface IPointsBoardSeasonService extends IService<PointsBoardSeason> {

    Integer querySeasonByTime(LocalDateTime time);
}
