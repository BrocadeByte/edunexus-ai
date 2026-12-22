package io.github.brocadebyte.edunexus.data.service;


import io.github.brocadebyte.edunexus.data.model.dto.TodayDataDTO;
import io.github.brocadebyte.edunexus.data.model.vo.TodayDataVO;

/**
 * @author wusongsong
 * @since 2022/10/13 9:27
 **/
public interface TodayDataService {

    /**
     * 获取今日数据
     * @return
     */
    TodayDataVO get();

    /**
     * 设置今日数据
     * @param todayDataDTO
     */
    void set(TodayDataDTO todayDataDTO);
}