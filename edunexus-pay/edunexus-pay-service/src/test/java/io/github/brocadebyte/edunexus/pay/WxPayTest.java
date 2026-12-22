package io.github.brocadebyte.edunexus.pay;

import io.github.brocadebyte.edunexus.pay.third.model.PayStatusResponse;
import io.github.brocadebyte.edunexus.pay.third.model.PrepayResponse;
import io.github.brocadebyte.edunexus.pay.third.model.RefundResponse;
import io.github.brocadebyte.edunexus.pay.third.wx.WxPayClient;
import io.github.brocadebyte.edunexus.pay.third.wx.WxPayService;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

@SpringBootTest
@EnabledIfEnvironmentVariable(named = "WECHAT_PAY_ENABLED", matches = "(?i)true")
public class WxPayTest {
    @Autowired
    private WxPayClient wxPayClient;
    @Autowired
    private WxPayService payService;

    String orderNo = "21294121545";
    String refundOrderNo1 = "2129412671345";
    String refundOrderNo2 = "2129412921345";

    @Test
    void testPreCreate() {
        PrepayResponse response = payService.createPrepayOrder("Iphone 12 128G", orderNo, 200);
        System.out.println("response = " + response);
    }

    @Test
    void testQueryPayStatus() {
        PayStatusResponse payStatusResponse = payService.queryPayOrderStatus(orderNo);
        System.out.println("payStatusResponse = " + payStatusResponse);
    }

    @Test
    void testRefund() {
        RefundResponse refundResponse = payService.refundOrder(orderNo, refundOrderNo1, 100, 200);
        System.out.println("refundResponse = " + refundResponse);
    }

    @Test
    void testQueryRefund() {
        RefundResponse refundResponse = payService.queryRefundStatus(orderNo, refundOrderNo1);
        System.out.println("refundResponse = " + refundResponse);
    }
}
