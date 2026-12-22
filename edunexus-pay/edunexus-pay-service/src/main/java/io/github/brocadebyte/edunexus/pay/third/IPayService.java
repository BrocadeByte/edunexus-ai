package io.github.brocadebyte.edunexus.pay.third;

import io.github.brocadebyte.edunexus.pay.third.model.PayStatusResponse;
import io.github.brocadebyte.edunexus.pay.third.model.PrepayResponse;
import io.github.brocadebyte.edunexus.pay.third.model.RefundResponse;

/**
 * 统一支付服务接口
 */
public interface IPayService {

    PrepayResponse createPrepayOrder(String title, String orderNo, Integer amount);

    PayStatusResponse queryPayOrderStatus(String payOrderNo);

    RefundResponse refundOrder(String payOrderNo, String refundOrderNo, Integer refundAmount, Integer totalAmount);

    RefundResponse queryRefundStatus(String orderNo, String refundOrderNo);
}
