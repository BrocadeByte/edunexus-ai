package io.github.brocadebyte.edunexus.data.service.impl;

import io.github.brocadebyte.edunexus.common.utils.BeanUtils;
import io.github.brocadebyte.edunexus.common.utils.JsonUtils;
import io.github.brocadebyte.edunexus.data.constants.RedisConstants;
import io.github.brocadebyte.edunexus.data.model.dto.TodayDataDTO;
import io.github.brocadebyte.edunexus.data.model.po.TodayDataInfo;
import io.github.brocadebyte.edunexus.data.model.vo.TodayDataVO;
import io.github.brocadebyte.edunexus.data.service.TodayDataService;
import io.github.brocadebyte.edunexus.data.utils.DataUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Service;

/**
 * @ClassName TodayDataServiceImpl
 * @Author wusongsong
 * @Date 2022/10/13 9:28
 * @Version
 **/
@Service
public class TodayDataServiceImpl implements TodayDataService {

    @Autowired
    private StringRedisTemplate redisTemplate;

    @Override
    public TodayDataVO get() {
        // 1.数据redis存储key
        String key = RedisConstants.KEY_TODAY + DataUtils.getVersion(1);
        // 2.获取数据
        Object originData = redisTemplate.opsForValue().get(key);
        // 2.1.数据判空
        if (originData == null) {
            return new TodayDataVO();
        }
        return JsonUtils.toBean(originData.toString(), TodayDataVO.class);
    }

    @Override
    public void set(TodayDataDTO todayDataDTO) {
        // 1.数据redis存储key
        String key = RedisConstants.KEY_TODAY + todayDataDTO.getVersion();
        // 2.数据转化
        TodayDataInfo todayDataInfo = BeanUtils.toBean(todayDataDTO, TodayDataInfo.class);
        // 3.数据存储
        redisTemplate.opsForValue().set(key, JsonUtils.toJsonStr(todayDataInfo));
    }
}
