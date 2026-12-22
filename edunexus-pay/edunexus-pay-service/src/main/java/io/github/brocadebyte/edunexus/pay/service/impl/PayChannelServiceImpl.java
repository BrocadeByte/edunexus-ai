package io.github.brocadebyte.edunexus.pay.service.impl;

import io.github.brocadebyte.edunexus.common.utils.BeanUtils;
import io.github.brocadebyte.edunexus.pay.sdk.dto.PayChannelDTO;
import io.github.brocadebyte.edunexus.pay.domain.po.PayChannel;
import io.github.brocadebyte.edunexus.pay.mapper.PayChannelMapper;
import io.github.brocadebyte.edunexus.pay.service.IPayChannelService;
import com.baomidou.mybatisplus.extension.service.impl.ServiceImpl;
import org.springframework.stereotype.Service;

/**
 * <p>
 * 支付渠道 服务实现类
 * </p>
 *
 * @author 虎哥
 * @since 2022-08-26
 */
@Service
public class PayChannelServiceImpl extends ServiceImpl<PayChannelMapper, PayChannel> implements IPayChannelService {

    @Override
    public Long addPayChannel(PayChannelDTO channelDTO) {
        // 1.属性转换
        PayChannel payChannel = BeanUtils.toBean(channelDTO, PayChannel.class);
        // 2.保存
        save(payChannel);
        return payChannel.getId();
    }

    @Override
    public void updatePayChannel(PayChannelDTO channelDTO) {
        // 1.属性转换
        PayChannel payChannel = BeanUtils.toBean(channelDTO, PayChannel.class);
        // 2.保存
        updateById(payChannel);
    }
}
