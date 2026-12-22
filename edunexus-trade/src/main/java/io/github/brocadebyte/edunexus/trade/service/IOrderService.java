package io.github.brocadebyte.edunexus.trade.service;

import io.github.brocadebyte.edunexus.common.domain.dto.PageDTO;
import io.github.brocadebyte.edunexus.pay.sdk.dto.PayResultDTO;
import io.github.brocadebyte.edunexus.trade.constants.OrderCancelReason;
import io.github.brocadebyte.edunexus.trade.domain.dto.PlaceOrderDTO;
import io.github.brocadebyte.edunexus.trade.domain.po.Order;
import com.baomidou.mybatisplus.extension.service.IService;
import io.github.brocadebyte.edunexus.trade.domain.po.OrderDetail;
import io.github.brocadebyte.edunexus.trade.domain.query.OrderPageQuery;
import io.github.brocadebyte.edunexus.trade.domain.vo.OrderConfirmVO;
import io.github.brocadebyte.edunexus.trade.domain.vo.OrderPageVO;
import io.github.brocadebyte.edunexus.trade.domain.vo.OrderVO;
import io.github.brocadebyte.edunexus.trade.domain.vo.PlaceOrderResultVO;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;

/**
 * <p>
 * 订单 服务类
 * </p>
 *
 * @author 虎哥
 * @since 2022-08-29
 */
public interface IOrderService extends IService<Order> {

    PlaceOrderResultVO placeOrder(PlaceOrderDTO placeOrderDTO);

    @Transactional
    void saveOrderAndDetails(Order order, List<OrderDetail> orderDetails);

    void cancelOrder(Long orderId, OrderCancelReason cancelReason);

    void deleteOrder(Long id);

    PageDTO<OrderPageVO> queryMyOrderPage(OrderPageQuery pageQuery);

    OrderVO queryOrderById(Long id);

    PlaceOrderResultVO queryOrderStatus(Long orderId);

    void handlePaySuccess(PayResultDTO payResult);

    PlaceOrderResultVO enrolledFreeCourse(Long courseId);

    OrderConfirmVO prePlaceOrder(List<Long> courseIds);

}
