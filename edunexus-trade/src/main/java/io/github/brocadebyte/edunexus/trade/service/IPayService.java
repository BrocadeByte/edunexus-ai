package io.github.brocadebyte.edunexus.trade.service;

import io.github.brocadebyte.edunexus.trade.domain.dto.OrderDelayQueryDTO;
import io.github.brocadebyte.edunexus.trade.domain.dto.PayApplyFormDTO;
import io.github.brocadebyte.edunexus.trade.domain.vo.PayChannelVO;

import java.util.List;

public interface IPayService {
    List<PayChannelVO> queryPayChannels();

    String applyPayOrder(PayApplyFormDTO payApply);

    void queryPayResult(OrderDelayQueryDTO message);
}
